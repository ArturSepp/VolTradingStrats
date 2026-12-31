"""Lesson 11. Roll short inverse straddles across simultaneous Friday expiries.

Call calculate() for the synthetic BTC ladder or pass prepared OCA observations.
The account uses coin units. Model allocations are signed fractions per leg.
"""

from enum import Enum
from typing import NamedTuple

import numpy as np
import pandas as pd
import qis
from option_chain_analytics import OptionsDataDFs, generate_simulated_options_data
from option_chain_analytics.deribit_history import DeribitHistory

import vol_trading_strats as vts


class Study(NamedTuple):
    """Unrounded choices, model lots, account executions and wealth on the Friday clock."""

    choices: pd.DataFrame
    before: pd.DataFrame
    model: pd.DataFrame
    after: pd.DataFrame
    fills: pd.DataFrame
    nav: pd.Series
    source: str


def simulated_panel() -> OptionsDataDFs:
    """Generate fixed strikes and inverse BTC quotes, including simulated expiry marks."""
    clock = pd.date_range("2023-12-29 08:00", periods=4, freq="W-FRI", tz="UTC")
    spot = pd.Series([100., 100., 100., 106.25], index=clock)
    panel = generate_simulated_options_data(
        ticker="BTC", value_times=clock[1:], spot_prices=spot.iloc[1:].tolist(),
        expiries=pd.date_range(clock[2], periods=7, freq="W-FRI"),
        strike_multipliers=[.875, 1., 1.125], contract_size=1.,
        base_vol=.60, skew=0., term_slope=0., rate=0., dividend_yield=0.,
    )
    x = panel.chain_ts[[
        "exchange_time", "expiry", "contract", "optiontype", "strike", "contract_size",
        "mark_price", "bid_price", "ask_price", "forward_price", "delta", "gamma", "vega", "theta",
    ]].copy()
    x["usd_multiplier"] = x.forward_price
    for field in ("mark_price", "bid_price", "ask_price"):
        x[field] /= x.forward_price

    # Only the simulation generates terminal quotes, once per instrument at its own fixing.
    terminal = x.loc[x.expiry.isin(clock)].drop_duplicates("contract").copy()
    terminal["exchange_time"] = terminal.expiry
    fixing = terminal.expiry.map(spot)
    terminal["forward_price"] = terminal["usd_multiplier"] = fixing
    sign = np.where(terminal.optiontype == "C", 1., -1.)
    terminal["mark_price"] = (sign * (fixing - terminal.strike)).clip(lower=0.) / fixing
    terminal[["bid_price", "ask_price", "delta", "gamma", "vega", "theta"]] = np.nan
    market = pd.DataFrame(dict(close=spot, mark_price=spot, perp_observed=True))
    return OptionsDataDFs(pd.concat([x, terminal], ignore_index=True), market, "BTC")


def _require(frame, *fields):
    if not isinstance(frame, pd.DataFrame) or not frame.columns.is_unique:
        raise ValueError("Require a table with unique fields")
    missing = set(fields).difference(frame.columns)
    if missing:
        raise ValueError(f"Missing fields {sorted(missing)}")


def _utc(times, field):
    if (not isinstance(times.dtype, pd.DatetimeTZDtype)
            or str(times.dtype.tz) != "UTC" or times.isna().any()):
        raise ValueError(f"Require complete UTC timestamps for {field}")


def _observed(history):
    if not isinstance(history, DeribitHistory) or history.ticker not in ("BTC", "ETH"):
        raise ValueError("Supply BTC or ETH DeribitHistory")
    header = history.manifest.get("header") if isinstance(history.manifest, dict) else None
    if (not isinstance(header, dict) or header.get("ticker") != history.ticker
            or not header.get("generation")):
        raise ValueError("Missing or inconsistent ticker and generation")
    settings = header.get("settings")
    units = settings.get("units") if isinstance(settings, dict) else None
    expected = dict(price="coin", index="USD", forward="USD", multiplier="forward")
    if not isinstance(units, dict) or any(units.get(k) != v for k, v in expected.items()):
        raise ValueError("Require coin premiums, USD prices and forward multiplier")
    sizes = units.get("contract_size")
    size = sizes.get(history.ticker) if isinstance(sizes, dict) else None
    x, trace = history.chain_ts, history.provenance
    keys = ["exchange_time", "contract"]
    _require(x, *keys, "contract_size")
    _require(trace, *keys, "source_time", "forward_source", "estimated", "ticker")
    _utc(x.exchange_time, "exchange_time")
    for field in ("exchange_time", "source_time", "forward_source"):
        _utc(trace[field], field)
    if (type(size) not in (int, float) or not np.isfinite(size) or size <= 0
            or not x.contract_size.eq(size).fillna(False).all()):
        raise ValueError("Missing or inconsistent contract size")
    for frame in (x, trace):
        duplicate = frame.duplicated(keys)
        if duplicate.any():
            raise ValueError(f"duplicate contract observation at {frame.exchange_time[duplicate].iloc[0]}")
    matched = x[keys].merge(trace[keys], how="outer", indicator=True)
    if not trace.ticker.eq(history.ticker).fillna(False).all() or not matched["_merge"].eq("both").all():
        raise ValueError("Unmatched provenance for option observations")
    if not pd.api.types.is_bool_dtype(trace.estimated) or trace.estimated.fillna(True).any():
        raise ValueError("Estimated marks cannot establish the observed ladder")
    if (trace.source_time != trace.exchange_time).any() or (trace.forward_source > trace.exchange_time).any():
        raise ValueError("Require current quotes and no future forward")
    if "estimated" in x and not x.estimated.eq(False).fillna(False).all():
        raise ValueError("Estimated marks in chain")
    if "source_time" in x:
        _utc(x.source_time, "source_time")
        if not x.source_time.eq(x.exchange_time).all():
            raise ValueError("Require current quotes in chain")
    source = f"{history.ticker} generation {header['generation']} | supplied strikes only"
    return OptionsDataDFs(**history.as_options_data()), source


def _weekly(panel):
    market, x = panel.spot_data, panel.chain_ts
    _require(market, "close", "mark_price", "perp_observed")
    idx = market.index
    _utc(idx, "market clock")
    if idx.empty or not idx.is_unique or not idx.is_monotonic_increasing:
        raise ValueError("Require an ordered market clock without duplicates")
    clock = pd.date_range(idx[0], idx[-1], freq="W-FRI")
    if (len(clock) < 2 or clock[0] != idx[0] or clock[-1] != idx[-1]
            or clock[0] != clock[0].normalize() + pd.Timedelta(hours=8) or not clock.isin(idx).all()):
        raise ValueError("Need every Friday at 08:00 UTC from seed through final decision")
    market = market.loc[clock].copy()
    if (not pd.api.types.is_bool_dtype(market.perp_observed)
            or not market.perp_observed.fillna(False).all()):
        raise ValueError("Require observed perpetual marks")
    for name, raw in (("close", "index_price"), ("mark_price", "perp_mark_price")):
        if raw in market and not market[name].eq(market[raw]).fillna(False).all():
            raise ValueError(f"Inconsistent observed {raw}")
    _require(x, "exchange_time", "contract", "expiry", "optiontype", "strike", "contract_size",
             "forward_price", "usd_multiplier", "bid_price", "ask_price", "mark_price", "delta")
    _utc(x.exchange_time, "exchange_time")
    _utc(x.expiry, "expiry")
    x = x.loc[x.exchange_time.isin(clock[1:])].copy()
    for frame, fields in (
        (market, ("close", "mark_price")), (x, ("strike", "forward_price", "contract_size")),
    ):
        for field in fields:
            if not pd.api.types.is_numeric_dtype(frame[field]) or pd.api.types.is_bool_dtype(frame[field]):
                raise ValueError(f"Require numeric {field}")
            values = frame[field].to_numpy(dtype=float)
            if not np.isfinite(values).all() or (values <= 0).any():
                raise ValueError(f"Require positive {field}")
    if "underlying_index" in x and not x.underlying_index.eq(panel.ticker).fillna(False).all():
        raise ValueError("Inconsistent underlying ticker")
    if not x.usd_multiplier.eq(x.forward_price).fillna(False).all():
        raise ValueError("Require forward as USD multiplier")
    if (not x.optiontype.isin(["P", "C"]).all()
            or not x.contract.map(lambda c: isinstance(c, str) and bool(c.strip())).all()
            or x.groupby("contract")[["expiry", "strike", "optiontype"]].nunique().gt(1).any().any()):
        raise ValueError("Missing or unstable contract identity")
    # Greeks are optional for an unhedged account. Never manufacture a missing mark.
    for field in ("gamma", "vega", "theta"):
        if field not in x:
            x[field] = np.nan
    return OptionsDataDFs(x.sort_values(["exchange_time", "contract"]).reset_index(drop=True),
                          market, panel.ticker)


def _choices(panel, t):
    """Require the full Friday calendar and rank current strikes against spot."""
    spot = panel.spot_data.at[t, "close"]
    day = panel.chain_ts.loc[panel.chain_ts.exchange_time == t]
    # OCA generate_roll_maturities omits absent expiries. Check the calendar before selection.
    dates = pd.date_range(t, t + pd.DateOffset(months=1), freq="W-FRI", inclusive="right")
    for expiry in dates:
        quotes = day.loc[day.expiry == expiry]
        if quotes.empty:
            raise ValueError(f"overlapping maturities unavailable at {t}, missing {expiry}")
        if quotes.strike.nunique() < 2:
            raise ValueError(f"insufficient strike universe at {t} for {expiry}")
        # The VTS ATM preset targets the dated forward. This lesson fixes the nearest spot
        # strike first so that a missing side cannot silently move the pair to another strike.
        strike = min(quotes.strike, key=lambda k: (abs(k - spot), k))
        pair = quotes.loc[quotes.strike == strike].sort_values("contract").drop_duplicates("optiontype")
        if not pair.delta.between(-1, 1).fillna(False).all():
            raise ValueError(f"Invalid live delta at {t} for {expiry}")
        selection = vts.short_straddles(
            OptionsDataDFs(pair, panel.spot_data.loc[[t]], panel.ticker),
            strike=strike, max_entry_dte=31, exit_dte=0, quote_unit="coin",
        )
        if selection.opportunities.empty:
            raise ValueError(f"absent required leg or invalid quote at {t} for {expiry}, strike {strike}")
        put, call = selection.opportunities.iloc[0].contracts
        yield expiry, spot, strike, put, call


def _schedule(data, allocation):
    # One VTS portfolio policy selects one package. Keep separate lots across all expiries.
    active = {}
    choices, rows, before, after = [], [], [], []
    for t in data.spot_data.index[1:]:
        marks = data.chain_ts.loc[data.chain_ts.exchange_time == t].set_index("contract").mark_price
        for key, (contract, size, due) in list(active.items()):
            before.append((t, key, contract, size))
            price = marks.get(contract, np.nan)
            if pd.isna(price) or not np.isfinite(price) or price < 0:
                raise ValueError(f"missing close mark or holding mark for {contract} at {t}")
            if t == due:
                rows.append((t, "close", key, contract, size))
                del active[key]
        ladder = list(_choices(data, t))
        size = -allocation / len(ladder)
        for expiry, spot, strike, put, call in ladder:
            due = min(expiry, t + pd.Timedelta(weeks=2))
            choices.append((t, expiry, spot, strike, put, call, size, due))
            for right, contract in (("P", put), ("C", call)):
                key = f"{t:%Y%m%d}-{expiry:%Y%m%d}-{right}"
                rows.append((t, "add", key, contract, size))
                active[key] = contract, size, due
        after.extend((t, key, symbol, weight) for key, (symbol, weight, _) in active.items())
    positions = ["timestamp", "trade_id", "contract", "allocated_size"]
    return (
        pd.DataFrame(choices, columns=["timestamp", "expiry", "spot", "strike", "put", "call",
                                       "allocated_size", "due"]),
        pd.DataFrame(before, columns=positions),
        pd.DataFrame(rows, columns=vts.MODEL_PORTFOLIO_COLUMNS),
        pd.DataFrame(after, columns=positions),
    )


def calculate(history: DeribitHistory | None = None, *, allocation: float = .25) -> Study:
    """Roll a fraction of the fixed two-coin trading level per right at each Friday fixing."""
    if type(allocation) not in (int, float) or not 0 < allocation <= 1:
        raise ValueError("Weekly allocation per right must be in (0, 1]")
    if history is None:
        panel, source = simulated_panel(), "Synthetic BTC | fixed strikes | flat 60% IV | zero carry"
    else:
        panel, source = _observed(history)
    data = _weekly(panel)
    clock = data.spot_data.index
    choices, before, model, after = _schedule(data, allocation)
    policy = vts.OptionSettlementPolicy.CRYPTO_EXPIRY_MARK
    validated = vts.validate_model_portfolio(
        model, data=data, account_clock=clock, settlement_policy=policy,
    )
    spec = vts.AccountSpecs(
        portfolio_sizing=vts.PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL,
        pnl_accounting=vts.PnlAccounting.COIN, initial_deposit_coin=2., trade_level_coin=2.,
        delta_hedging=vts.DeltaHedging.NONE, traded_premium_charge=0.,
    )
    report = vts.backtest_account_portfolio(
        data, model_portfolio=validated, account_specs=spec, settlement_policy=policy,
        account_portfolio_event_freq="W-FRI", hour_offset=8,
        time_period=qis.TimePeriod(clock[0], clock[-1]),
    )
    return Study(choices, before, model, after, report.model_event_log, report.account_ledger.nav, source)


class Locals(Enum):
    PORTFOLIO_ROLLS = 1


def run_local(local: Locals):
    if local is not Locals.PORTFOLIO_ROLLS:
        raise ValueError(f"Unknown local case: {local}")
    study = calculate()
    print(study.source)
    print("Friday 08:00 UTC | nearest spot strike, then lower strike, then contract ID")
    print("25% per right / 4 Fridays = 6.25% short per leg | 2 BTC level gives -0.125 BTC")
    print("Close at expiry or after two weeks. Close rows repeat the original signed allocation.")
    print("Unhedged | coin marks | no fees | open lots remain marked at the last observation")
    for t, ladder in study.choices.groupby("timestamp"):
        print(f"\n{t} | spot USD {ladder.spot.iloc[0]:g} | NAV {study.nav.at[t]:.7f} BTC")
        print(ladder[["expiry", "strike", "put", "call"]].to_string(index=False))
        print("Model weights before and after | executed position units in BTC")
        before = study.before.loc[study.before.timestamp == t].set_index("trade_id")
        after = study.after.loc[study.after.timestamp == t].set_index("trade_id")
        trades = study.fills.loc[study.fills.timestamp == t].set_index("trade_id")
        view = trades[["log_type_model", "allocated_size", "position_units"]].copy()
        view = view.reindex(trades.index.union(after.index, sort=False))
        view.insert(0, "before", before.allocated_size)
        view["after"] = after.allocated_size
        view["log_type_model"] = view.log_type_model.fillna("keep")
        print(view.to_string(na_rep="-"))


if __name__ == "__main__":
    run_local(local=Locals.PORTFOLIO_ROLLS)
