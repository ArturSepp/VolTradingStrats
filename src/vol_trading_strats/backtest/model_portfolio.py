"""The event contract between portfolio selection and account implementation."""

from __future__ import annotations

from collections.abc import Mapping
from numbers import Integral, Real
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from option_chain_analytics import OptionsDataDFs

    from .settlement import OptionSettlementPolicy


#: Required model columns in projection order. Each whole-lot close repeats the opening signed allocation at its own event time.
MODEL_PORTFOLIO_COLUMNS = ("timestamp", "log_type_model", "trade_id", "contract", "allocated_size")
_PACKAGE = ("package_id", "leg_id", "roll_id")
_AUDIT = ("reason", "reason_code", "source_timestamp", "quote_time")
_LEGACY = ("date", "leg_name", "size", "contract_data")


class ModelPortfolioError(ValueError):
    """Invalid model or failed replay. Inspect rejections for the affected batch."""

    def __init__(self, message: str, events: pd.DataFrame):
        super().__init__(message)
        columns = [c for c in (*MODEL_PORTFOLIO_COLUMNS, *_PACKAGE, *_AUDIT) if c in events]
        self.rejections = events.loc[:, columns].copy()
        self.rejections["status"] = "rejected"
        self.rejections["rejection_reason"] = message


def _utc(value, field: str) -> pd.Timestamp:
    t = pd.Timestamp(value)
    if pd.isna(t) or t.tzinfo is None:
        raise ValueError(f"{field} must be a timezone-aware timestamp")
    return t.tz_convert("UTC")


def _identifier(value) -> bool:
    return (isinstance(value, str) and bool(value.strip())) or (
        isinstance(value, Integral) and not isinstance(value, bool)
    )


def _normalise(events: pd.DataFrame, clock: pd.DatetimeIndex | None) -> pd.DataFrame:
    """Check model events, enforcing the account grid only when supplied."""
    if not events.columns.is_unique:
        raise ValueError("Duplicate model columns")
    missing = set(MODEL_PORTFOLIO_COLUMNS).difference(events)
    if missing:
        raise ValueError(f"Missing model columns {sorted(missing)}")
    extra = set(events).difference(MODEL_PORTFOLIO_COLUMNS, _PACKAGE, _AUDIT, _LEGACY)
    if extra:
        raise ValueError(f"Unsupported model columns {sorted(map(str, extra))}")
    if not events.log_type_model.isin(["add", "close", "hold"]).all():
        raise ValueError("Unsupported action. Use add or close a whole lot")
    # Legacy hold snapshots are informational, never orders or a change in size.
    log = events.loc[events.log_type_model != "hold"].copy().reset_index(drop=True)
    if {"package_id", "leg_id"}.intersection(log) and not set(_PACKAGE).issubset(log):
        raise ValueError("Package instructions require package_id, leg_id and roll_id")
    for column in ("trade_id", *_PACKAGE):
        if column in log and not log[column].map(_identifier).all():
            raise ValueError(f"{column} must be a non-empty string or integer")
    if not log.contract.map(lambda c: isinstance(c, str) and bool(c.strip())).all():
        raise ValueError("contract must be a non-empty OCA identifier")
    if not log.allocated_size.map(
        lambda n: isinstance(n, Real) and not isinstance(n, bool) and np.isfinite(n) and n != 0
    ).all():
        raise ValueError("allocated_size must be finite and nonzero")

    log["timestamp"] = pd.to_datetime([_utc(t, "timestamp") for t in log.timestamp], utc=True)
    for field in ("source_timestamp", "quote_time", "date"):
        if field in log:
            stamps = [pd.NaT if pd.isna(t) else _utc(t, field) for t in log[field]]
            log[field] = pd.to_datetime(stamps, utc=True)
            if (log[field] > log.timestamp).any():
                raise ValueError(f"Future {field} in model instructions")
            if field == "quote_time" and (log[field].notna() & log[field].ne(log.timestamp)).any():
                raise ValueError("Stale quote_time in model instructions")
    if clock is not None:
        bad = ~log.timestamp.isin(clock)
        if bad.any():
            raise ValueError(f"Off-grid model event at {log.loc[bad, 'timestamp'].iloc[0]}")
        if log.timestamp.eq(clock[0]).any():
            raise ValueError("The opening NAV timestamp is reserved for the account seed")
    if not log.timestamp.is_monotonic_increasing:
        raise ValueError("Instructions must be in chronological order")
    # Preserve declared order within an action, even if an input lists adds first.
    return (
        log.assign(_add=log.log_type_model.eq("add"))
        .sort_values(["timestamp", "_add"])
        .drop(columns="_add")
        .reset_index(drop=True)
    )


def _check_lots(log: pd.DataFrame) -> None:
    opened = {}
    used = set()
    legs = set()
    packages = {}
    identity = [c for c in _PACKAGE if c in log]
    for event in log.itertuples(index=False):
        key = event.trade_id
        ids = tuple(getattr(event, c) for c in identity)
        if event.log_type_model == "add":
            if key in used:
                raise ValueError(f"Duplicate trade_id {key}")
            if "package_id" in log:
                package = event.package_id
                if (package, event.leg_id) in legs:
                    raise ValueError(f"Duplicate leg_id in package {package}")
                legs.add((package, event.leg_id))
                opening = (event.timestamp, event.roll_id)
                if packages.setdefault(package, opening) != opening:
                    raise ValueError(f"Inconsistent opening time or roll_id for package {package}")
            opened[key] = (event.contract, event.allocated_size, ids)
            used.add(key)
        else:
            if key not in opened:
                raise ValueError(f"Unmatched close for trade_id {key} at {event.timestamp}")
            contract, size, identifiers = opened.pop(key)
            if event.contract != contract or identifiers != ids:
                raise ValueError(f"Close contract or leg identity differs for trade_id {key}")
            if event.allocated_size != size:
                raise ValueError(f"Close must preserve allocated_size for the whole lot {key}")


def check_quote_times(quotes: pd.DataFrame, *, inverse_source: bool = False) -> None:
    """Provenance may predate a session. An explicit quote time must match it."""
    fields = ("source_timestamp", "quote_time")
    if inverse_source and "source_time" in quotes:
        if quotes.source_time.isna().any():
            raise ValueError("Missing source_time in option data")
        fields += ("source_time",)
    for field in fields:
        if field not in quotes:
            continue
        observed = quotes.loc[quotes[field].notna(), [field, "exchange_time"]]
        if observed.empty:
            continue
        stamps = pd.DatetimeIndex([_utc(t, field) for t in observed[field]])
        if (stamps > observed.exchange_time).any():
            raise ValueError(f"Future {field} in option data")
        if field == "quote_time" and (stamps < observed.exchange_time).any():
            raise ValueError("Stale quote_time in option data")


def _check_quotes(log, data, clock, policy, *, active=None):
    """Use actual event slices. A mark carried for a holding cannot fill an action."""
    from .settlement import OptionSettlementPolicy

    chain = data.chain_ts
    incremental = active is not None
    if incremental:
        # OCA's indexed groups retain duplicate quotes. Avoid scanning the
        # complete raw chain for each order batch.
        t = log.timestamp.iloc[0]
        groups = data.chain_ts_group_by_time
        chain = groups.get_group(t) if t in groups.groups else chain.iloc[:0]
    else:
        active = {}
    if not isinstance(chain.exchange_time.dtype, pd.DatetimeTZDtype):
        raise TypeError("Option exchange_time must be timezone-aware")
    # Read the raw rows because OCA's get_time_slice keeps the first duplicate.
    requests = (
        log.loc[log.log_type_model == "add"] if policy.uses_cash_intrinsic_settlement else log
    )
    quotes = chain.loc[
        chain.exchange_time.isin(requests.timestamp) & chain.contract.isin(requests.contract)
    ].set_index(["exchange_time", "contract"], drop=False)
    # A quote for a different contract at an action time is not a requested fill.
    needed = pd.MultiIndex.from_frame(requests[["timestamp", "contract"]])
    quotes = quotes.loc[quotes.index.isin(needed)]
    check_quote_times(quotes)
    duplicates = quotes.index[quotes.index.duplicated()]
    quotes = quotes.loc[~quotes.index.duplicated()]
    references = []
    for event in log.itertuples(index=False):
        t, contract, key = event.timestamp, event.contract, event.trade_id
        label = f"{contract} ({key}) at {t}"
        closing = event.log_type_model == "close"
        provided = getattr(event, "contract_data", None)
        if provided is not None:
            if not isinstance(provided, Mapping):
                raise ValueError(f"Invalid contract_data for {label}")
            if provided.get("contract", contract) != contract:
                raise ValueError(f"Wrong contract_data identifier for {label}")
            if "exchange_time" in provided and _utc(provided["exchange_time"], "exchange_time") > t:
                raise ValueError(f"Future contract_data for {label}")
        if closing:
            ref = active.pop(key)
            expiry = ref["expiry"]
            if policy.uses_cash_intrinsic_settlement:
                if t < expiry or clock[clock.searchsorted(expiry)] != t:
                    raise ValueError(
                        f"Cash settlement requires the first expiry session for {label}"
                    )
                # An aligned spot series may forward fill through a missing expiry.
                spot = data.spot_data["close"].get(t)
                if not isinstance(spot, Real) or not np.isfinite(spot) or spot <= 0:
                    raise ValueError(f"Missing current settlement spot for {label}")
                references.append(ref)
                continue
            if t > expiry or (
                policy is OptionSettlementPolicy.US_INDEX_OPTION_MARK and t >= expiry
            ):
                raise ValueError(f"Invalid close at or after expiry for {label}")

        if (t, contract) in duplicates:
            raise ValueError(f"Duplicate option quote for {label}")
        if (t, contract) not in quotes.index:
            raise ValueError(f"Missing current option quote for {label}")
        quote = quotes.loc[(t, contract), :]
        mark = quote["mark_price"]
        if not isinstance(mark, Real) or not np.isfinite(mark) or mark < 0:
            raise ValueError(f"Invalid current mark for {label}")
        expiry = _utc(quote["expiry"], "expiry")
        if closing:
            if expiry != ref["expiry"]:
                raise ValueError(f"Changed contract expiry for {label}")
        else:
            if t >= expiry:
                raise ValueError(f"Cannot add an expired contract for {label}")
            ref = {"expiry": expiry}
            if policy.uses_cash_intrinsic_settlement:
                for field in ("strike", "contract_size"):
                    value = quote.get(field)
                    if not isinstance(value, Real) or not np.isfinite(value) or value <= 0:
                        raise ValueError(f"Invalid {field} for {label}")
                    ref[field] = value
                if quote.get("optiontype") not in ("C", "P"):
                    raise ValueError(f"Invalid optiontype for {label}")
                ref["optiontype"] = quote["optiontype"]
                if provided and any(provided.get(k, v) != v for k, v in ref.items()):
                    raise ValueError(f"Conflicting equity contract_data for {label}")
            active[key] = ref
        references.append(ref)
    if not incremental:
        for key, ref in active.items():
            if ref["expiry"] <= clock[-1]:
                raise ValueError(f"Missing close for expired trade_id {key}")
    if policy.uses_cash_intrinsic_settlement:
        log["contract_data"] = references


def validate_instructions(model_portfolio, account_clock, settlement_policy):
    """Validate the clock and whole-lot structure without reading any quotes."""
    from .settlement import OptionSettlementPolicy

    if not isinstance(model_portfolio, pd.DataFrame):
        raise TypeError("model_portfolio must be a DataFrame")
    try:
        if not isinstance(settlement_policy, OptionSettlementPolicy):
            raise TypeError("An explicit OptionSettlementPolicy is required")
        clock = pd.DatetimeIndex(account_clock)
        if (
            clock.empty
            or clock.tz is None
            or clock.hasnans
            or not clock.is_unique
            or not clock.is_monotonic_increasing
        ):
            raise ValueError("The account clock must be aware, nonempty, unique and increasing")
        clock = clock.tz_convert("UTC")
        log = _normalise(model_portfolio, clock)
        _check_lots(log)
        return log, clock
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ModelPortfolioError(str(exc), model_portfolio) from exc


def validate_model_portfolio(
    model_portfolio: pd.DataFrame,
    *,
    data: OptionsDataDFs,
    account_clock: pd.DatetimeIndex,
    settlement_policy: OptionSettlementPolicy,
) -> pd.DataFrame:
    """Validate dated instructions and quotes before any account fills.

    Args:
        model_portfolio: Chronological lots with time-zone-aware timestamps. Each add must
            supply a new trade ID. A close repeats the identifiers and full signed allocation.
            Hold rows are ignored.
        data: Prepared OCA observations for each actionable contract. Quote closes need a
            current mark. Equity expiry needs the current spot close.
        account_clock: Unique increasing observation times with a time zone. The first
            observation seeds NAV and cannot carry an order.
        settlement_policy: Market rule for quote availability, contract size and the time of
            settlement.

    Returns:
        A UTC copy of actionable rows with closes before additions at equal times.

    Raises:
        TypeError: The model is not a DataFrame.
        ModelPortfolioError: The clock, instructions, settlement rule or required observations
            fail validation. Inspect ``rejections`` for the affected rows.
    """
    log, clock = validate_instructions(model_portfolio, account_clock, settlement_policy)
    try:
        if not log.empty:
            _check_quotes(log, data, clock, settlement_policy)
        return log
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ModelPortfolioError(str(exc), model_portfolio) from exc


class ReplayQuotes:
    """Check only orders still eligible at this point in a risk-controlled replay."""

    def __init__(self, data, clock, policy, model):
        self.data = data
        self.clock = clock
        self.policy = policy
        self.active = {}
        self.closing = set(model.loc[model.log_type_model.eq("close"), "trade_id"])

    def decline(self, batch):
        for trade_id in batch.trade_id:
            self.active.pop(trade_id)

    def check(self, batch):
        if batch.empty:
            return
        try:
            _check_quotes(batch, self.data, self.clock, self.policy, active=self.active)
            for row in batch.itertuples(index=False):
                if (
                    row.log_type_model == "add"
                    and row.trade_id not in self.closing
                    and self.active[row.trade_id]["expiry"] <= self.clock[-1]
                ):
                    raise ValueError(f"Missing close for expired trade_id {row.trade_id}")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ModelPortfolioError(str(exc), batch) from exc


def execution_log(events: pd.DataFrame, fills: dict) -> pd.DataFrame:
    """Match real account actions to instructions even when detailed history is off."""
    keys = [
        (e.timestamp, e.log_type_model, e.trade_id, e.contract)
        for e in events.itertuples(index=False)
    ]
    if len(fills) != len(keys) or set(keys) != fills.keys():
        raise ModelPortfolioError("Unreconciled account actions", events)
    audit = events.drop(columns=list(_LEGACY), errors="ignore").copy()
    audit["num_contracts"] = [fills[k] for k in keys]
    audit["status"] = "executed"
    return audit
