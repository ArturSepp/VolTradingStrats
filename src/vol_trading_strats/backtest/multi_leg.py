"""Single-expiry option packages on the observed OCA chain clock."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from heapq import heappop, heappush
from math import isfinite
from typing import TYPE_CHECKING, Literal

import numpy as np
import pandas as pd

from .leg_selection import Leg, compile_legs, number, solve_slice
from .model_portfolio import check_quote_times
from .strategy_results import StrategyResults

if TYPE_CHECKING:
    from option_chain_analytics import OptionsDataDFs


PortfolioPolicy = Callable[[pd.Timestamp, pd.DataFrame], tuple[str, float] | None]

_PACKAGE_FIELDS = [
    "entry_time",
    "expiry",
    "entry_dte",
    "package_id",
    "contracts",
    "strikes",
    "deltas",
    "entry_value",
    "quote_unit",
]
_OUTCOMES = [
    "exit_time",
    "exit_value",
    "mark_pnl",
    "status",
    "mark_return",
    "selected",
    "allocation",
]
_LEG_FIELDS = [
    "contract",
    "strike",
    "delta",
    "bid_price",
    "ask_price",
    "entry_mark",
    "spread",
    "leg_id",
    "ratio",
    "target_delta",
    "right",
    "target_strike",
    "quote_time",
    "fallback_reason",
    "exit_mark",
]
# Preserve the column order of the P2a single-call study, including empty studies.
_SINGLE_FIELDS = [
    "entry_time",
    "expiry",
    "contract",
    "strike",
    "delta",
    "bid_price",
    "ask_price",
    "entry_mark",
    "entry_dte",
    "spread",
    "exit_time",
    "exit_mark",
    "status",
    "mark_return",
    "dte_range",
    "selected",
    "package_id",
    "leg_id",
    "ratio",
    "target_delta",
]


def _prepare_chain(source, rights, floor, width, cap):
    for field in ("underlying_index", "underlying"):
        if field in source and source[field].nunique(dropna=False) > 1:
            raise ValueError("Use one underlying per study")
    fields = [
        "exchange_time",
        "expiry",
        "contract",
        "optiontype",
        "strike",
        "delta",
        "bid_price",
        "ask_price",
        "mark_price",
    ]
    references = ["forward_price", "underlying_price", "index_price", "spot_price"]
    optional = [*references, "source_time", "source_timestamp", "quote_time"]
    missing = set(fields).difference(source)
    if missing:
        raise ValueError(f"Missing chain columns {sorted(missing)}")
    quotes = source[fields + [f for f in optional if f in source]].reset_index(drop=True).copy()
    for key in ("exchange_time", "expiry"):
        times = pd.DatetimeIndex(quotes[key])
        if len(times) and (times.tz is None or times.hasnans):
            raise ValueError(f"{key} must have a time zone and contain no missing values")
        quotes[key] = pd.to_datetime(times, utc=True)
    # Retain the full observed clock. A slice with only the opposite right
    # still needs an entry rejection or a scheduled exit attempt.
    check_quote_times(quotes, inverse_source=True)
    if not all(isinstance(c, str) and c.strip() for c in quotes.contract):
        raise ValueError("Contracts require a nonempty OCA identifier")
    if quotes.duplicated(["exchange_time", "contract"]).any():
        raise ValueError("Require one quote per timestamp and contract")
    numeric = ["strike", "delta", "bid_price", "ask_price", "mark_price"]
    for col in [*numeric, *references]:
        if col in quotes:
            quotes[col] = pd.to_numeric(quotes[col], errors="coerce").astype(float)
    identity = quotes.groupby("contract")[["expiry", "strike", "optiontype"]].nunique()
    if identity.gt(1).any().any():
        raise ValueError("A contract must identify one expiry, strike and right")
    quotes["entry_dte"] = (
        quotes.expiry.dt.normalize() - quotes.exchange_time.dt.normalize()
    ).dt.days
    quotes["spread"] = quotes.ask_price - quotes.bid_price
    quotes["eligible"] = (
        quotes.optiontype.isin(rights)
        & np.isfinite(quotes[numeric]).all(axis=1)
        & quotes.strike.gt(0)
        & quotes.mark_price.gt(0)
        & quotes.bid_price.gt(floor)
        & quotes.ask_price.gt(floor)
        & quotes.spread.ge(0)
        & quotes.spread.between(width - 1e-12, cap + 1e-12)
    )
    return quotes


def _package_id(t, expiry, legs):
    if len(legs) == 1:
        leg = legs[0]
        prefix = ("L" if leg["ratio"] > 0 else "S") + leg["right"]
        return f"{prefix}:{t.isoformat()}:{leg['contract']}"
    return f"ML:{t.isoformat()}:{expiry.isoformat()}"


def _choose(t, entries, policy):
    if not entries:
        return None, 0.0
    if policy is None:
        return entries[0]["package_id"], 1.0
    # Construct a fresh entry-only view even if the policy mutates its input.
    choice = policy(t, pd.DataFrame(entries, columns=_PACKAGE_FIELDS))
    if choice is None:
        return None, 0.0
    if not isinstance(choice, tuple) or len(choice) != 2:
        raise ValueError("policy must return (package_id, positive allocation) or None")
    key, size = choice
    if not any(row["package_id"] == key for row in entries):
        raise ValueError("policy selected an unavailable package")
    allocation = number(size, "allocation")
    if allocation <= 0:
        raise ValueError("allocation must be positive")
    return key, allocation


def _close(t, row, legs, marks, capital):
    """Attempt a single scheduled close. Never revisit missing observations."""
    prices = [marks.get(leg["contract"], np.nan) for leg in legs]
    if t >= row["expiry"] or not all(isfinite(p) and p >= 0 for p in prices):
        row["status"] = "missing_exit"
        return
    for leg, price in zip(legs, prices):
        leg["exit_mark"] = price
    value = sum(leg["ratio"] * leg["exit_mark"] for leg in legs)
    pnl = value - row["entry_value"]
    row.update(exit_time=t, exit_value=value, mark_pnl=pnl, status="closed")
    if capital is not None:
        row["mark_return"] = pnl / capital
    elif len(legs) == 1 and legs[0]["right"] == "C" and legs[0]["ratio"] == 1:
        row["mark_return"] = value / row["entry_value"] - 1.0


def _results(packages, details, rejected, single, maximum, interval):
    picks = pd.DataFrame(packages, columns=[*_PACKAGE_FIELDS, *_OUTCOMES])
    for name in ("entry_time", "expiry", "exit_time"):
        picks[name] = pd.to_datetime(picks[name], utc=True)
    picks["selected"] = picks.selected.astype(bool)
    picks["mark_return"] = picks.mark_return.astype(float)
    picks["entry_dte"] = picks.entry_dte.astype(int)
    picks["dte_range"] = pd.cut(picks.entry_dte, range(0, maximum + interval, interval))
    grouped = picks.groupby("dte_range", observed=True)
    summary = grouped.agg(
        opportunities=("package_id", "size"),
        closed=("exit_time", "count"),
        mean_mark_return=("mark_return", "mean"),
        median_mark_return=("mark_return", "median"),
    )
    summary["unresolved"] = summary.opportunities - summary.closed
    summary["missing_exit"] = (
        picks.status.eq("missing_exit").groupby(picks.dte_range, observed=True).sum()
    )
    summary["open"] = summary.unresolved - summary.missing_exit
    legs = pd.DataFrame(
        [leg for package in details for leg in package], columns=["package_id", *_LEG_FIELDS]
    )
    if single:
        picks = pd.concat([picks, legs.drop(columns="package_id")], axis=1)
        picks = picks[[*_SINGLE_FIELDS, *[c for c in picks if c not in _SINGLE_FIELDS]]]
        legs = None
    errors = pd.DataFrame(rejected, columns=["entry_time", "expiry", "reason"])
    return StrategyResults(summary, picks, leg_details=legs, rejections=errors)


def multi_leg(
    data: OptionsDataDFs,
    *,
    legs: Sequence[Leg],
    max_entry_dte: int = 60,
    exit_dte: int = 30,
    dte_interval: int = 7,
    min_bid_ask: float = 0.0,
    min_spread: float = 0.0,
    max_spread: float | None = None,
    strike_order: Literal["ascending", "descending"] = "ascending",
    capital: float | None = None,
    quote_unit: str = "native",
    policy: PortfolioPolicy | None = None,
) -> StrategyResults:
    """Study complete same-expiry packages and produce dated SS instructions.

    Each leg selects by absolute delta band, ATM, fixed strike or anchor plus
    offset. Independent puts must be below calls. Within each right, declare
    increasing strikes or select descending order. Explicit links can share K.
    Incomplete structures are recorded in results.rejections. No leg is netted.

    Entry DTE is a UTC calendar difference in (exit_dte, max_entry_dte].
    Both quotes must exceed min_bid_ask. Spread bounds are inclusive. All
    price filters and signed package values are in native premium units,
    e.g. USD per share or BTC per unit. quote_unit labels, never converts.
    Supply positive capital in those units for P&L / capital per package.
    Without it only a unit long call reports a gross premium return.

    The default selects the longest complete expiry while flat, after the
    first NAV observation. To override the schedule, signal or size, pass
    policy(timestamp, candidates) returning None or (package_id, multiplier).
    It sees only today's entry fields while flat. Multipliers scale orders,
    leaving independent research values per package. A due package closes
    before a new entry. An unobserved future exit leaves a position open.
    With exit_dte=0 the first session at or after the exact expiry records
    settlement without valuing it. At positive exit DTE a missing scheduled
    mark blocks further rolls and model replay.
    """
    specs = compile_legs(legs, strike_order)
    for name, value in (("max_entry_dte", max_entry_dte), ("dte_interval", dte_interval)):
        if type(value) is not int or value <= 0:
            raise ValueError(f"{name} must be a positive integer, got {value!r}")
    if type(exit_dte) is not int or not 0 <= exit_dte < max_entry_dte:
        raise ValueError(f"exit_dte must be an integer in [0, {max_entry_dte}), got {exit_dte!r}")
    floor = number(min_bid_ask, "min_bid_ask")
    width = number(min_spread, "min_spread")
    cap = np.inf if max_spread is None else number(max_spread, "max_spread")
    if min(floor, width) < 0 or width > cap:
        raise ValueError("Require nonnegative quote limits and min_spread <= max_spread")
    if capital is not None and number(capital, "capital") <= 0:
        raise ValueError("capital must be positive")
    if not isinstance(quote_unit, str) or not quote_unit.strip():
        raise ValueError("quote_unit must be a nonempty label")
    if policy is not None and not callable(policy):
        raise TypeError("policy must be callable")
    quotes = _prepare_chain(data.chain_ts, {s.spec.right for s in specs}, floor, width, cap)
    sessions = quotes.groupby("exchange_time", sort=True)
    spot = getattr(data, "spot_data", None)
    single = len(specs) == 1
    packages, details, rejected = [], [], []
    pending = []
    active = None
    for session, (t, day) in enumerate(sessions):
        # A due observation is consumed even if this session has no requested rights.
        if pending and pending[0][0] <= t:
            marks = dict(zip(day.contract, day.mark_price)) if exit_dte else {}
            while pending and pending[0][0] <= t:
                _, index = heappop(pending)
                row = packages[index]
                if exit_dte == 0:
                    row.update(exit_time=t, status="settled")
                else:
                    _close(t, row, details[index], marks, capital)
                if index == active and row["status"] in ("closed", "settled"):
                    active = None

        start = len(packages)
        window = day.loc[day.entry_dte.between(exit_dte + 1, max_entry_dte)]
        close = spot["close"].get(t) if isinstance(spot, pd.DataFrame) and "close" in spot else None
        window = window.sort_values("expiry", ascending=False)
        for expiry, group in window.groupby("expiry", sort=False):
            selected, reason = solve_slice(specs, group, close)
            if selected is None:
                rejected.append((t, expiry, reason))
                continue
            key = _package_id(t, expiry, selected)
            for leg in selected:
                leg.update(package_id=key, exit_mark=np.nan)
                if single:
                    leg["leg_id"] = "call" if leg["right"] == "C" else "put"
            row = {
                "entry_time": t,
                "expiry": expiry,
                "entry_dte": int(group.entry_dte.iloc[0]),
                "package_id": key,
                "contracts": tuple(q["contract"] for q in selected),
                "strikes": tuple(q["strike"] for q in selected),
                "deltas": tuple(q["delta"] for q in selected),
                "entry_value": sum(q["ratio"] * q["entry_mark"] for q in selected),
                "quote_unit": quote_unit,
                "exit_time": pd.NaT,
                "exit_value": np.nan,
                "mark_pnl": np.nan,
                "status": "open",
                "mark_return": np.nan,
                "selected": False,
                "allocation": 0.0,
            }
            packages.append(row)
            details.append(selected)
        for index in range(start, len(packages)):
            expiry = packages[index]["expiry"]
            due = expiry if exit_dte == 0 else expiry.normalize() - pd.Timedelta(days=exit_dte)
            heappush(pending, (due, index))
        if active is None and session > 0:
            key, scale = _choose(t, packages[start:], policy)
            for index in range(start, len(packages)):
                if packages[index]["package_id"] == key:
                    packages[index].update(selected=True, allocation=scale)
                    active = index
                    break

    return _results(packages, details, rejected, single, max_entry_dte, dte_interval)
