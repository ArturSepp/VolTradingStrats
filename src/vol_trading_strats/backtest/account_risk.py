"""Account-only drawdown policy and audit trail. No strategy or selector dependencies."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from numbers import Real
from typing import Literal

import numpy as np
import pandas as pd

from .model_portfolio import ModelPortfolioError, check_quote_times


@dataclass(frozen=True, kw_only=True)
class AccountRiskPolicy:
    """Stop trading at an inclusive loss threshold in deposit currency.

    Test marked equity after accruals, before new orders. Reject a batch whose projected equity
    reaches or falls below the floor. A marked-equity or hedge-cost stop closes live options
    using current quotes, unwinds the hedge and blocks reentry.

    Attributes:
        equity_stop: Required fraction strictly between zero and one. For example, 0.10 sets
            the NAV floor at 90% of the reference.
        reference: Use ``high_water_mark`` for the highest prior closing NAV including the seed
            or ``initial_deposit`` for a fixed base.
        reentry: Only ``never`` is supported. After a stop no further options open and the
            hedge stays flat. Any directly invested coin remains.
        venue_margin: Reserved for venue margin. Must be ``None``.
        initial_margin: Unsupported initial margin. Must be ``None``.
        maintenance_margin: Unsupported maintenance margin. Must be ``None``.
    """

    equity_stop: float | None = None
    reference: Literal["high_water_mark", "initial_deposit"] = "high_water_mark"
    reentry: Literal["never"] = "never"
    venue_margin: object | None = None
    initial_margin: float | None = None
    maintenance_margin: float | None = None

    def __post_init__(self):
        if any(
            x is not None for x in (self.venue_margin, self.initial_margin, self.maintenance_margin)
        ):
            raise NotImplementedError("Venue, initial and maintenance margin are unsupported")
        loss = self.equity_stop
        if (
            isinstance(loss, bool)
            or not isinstance(loss, Real)
            or not isfinite(loss)
            or not 0 < loss < 1
        ):
            raise ValueError("equity_stop must be a finite fraction strictly between 0 and 1")
        if self.reference not in ("high_water_mark", "initial_deposit"):
            raise ValueError("reference must be high_water_mark or initial_deposit")
        if self.reentry != "never":
            raise NotImplementedError("Only reentry='never' is supported")


class EquityStop:
    """One mutable controller per replay. Decisions use only the current and past rows."""

    def __init__(self, policy, initial, clock):
        self.policy = policy
        self.reference = initial
        self.stop_time = None
        self.forced = None
        self.declined = set()
        self.log = pd.DataFrame(index=clock)
        self.log["reference_nav"] = float(initial)
        self.log["floor_nav"] = initial * (1 - policy.equity_stop)
        self.log["marked_nav"] = float(initial)
        self.log["projected_nav"] = np.nan
        self.log["rebalance_nav"] = np.nan
        self.log["reason"] = "active"
        self.log["reentry"] = policy.reentry

    @property
    def stopped(self):
        return self.stop_time is not None

    def observe(self, t, previous, marked):
        if not isfinite(marked):
            raise ArithmeticError(f"Invalid pre-trade equity at {t}")
        if self.policy.reference == "high_water_mark":
            self.reference = max(self.reference, previous)
        self.floor = self.reference * (1 - self.policy.equity_stop)
        self.log.at[t, "reference_nav"] = self.reference
        self.log.at[t, "floor_nav"] = self.floor
        self.log.at[t, "marked_nav"] = marked
        if self.stopped:
            self.log.at[t, "reason"] = "locked"
        elif marked <= self.floor:
            self.trigger(t, "equity_stop")

    def check_rebalance(self, t, projected):
        """Flatten instead of paying a discretionary rebalance through the floor."""
        if not isfinite(projected):
            raise ArithmeticError(f"Invalid projected hedge charge at {t}")
        self.log.at[t, "rebalance_nav"] = projected
        if projected <= self.floor:
            self.trigger(t, "hedge_cost_limit")

    def trigger(self, t, reason):
        self.stop_time = t
        self.log.at[t, "reason"] = reason

    def admit(self, t, batch, projected):
        """Accept all legs together or refuse the entire timestamp without a fill."""
        if not isfinite(projected):
            raise ArithmeticError(f"Invalid projected equity at {t}")
        self.log.at[t, "projected_nav"] = projected
        if projected > self.floor:
            return True
        self.declined.update(batch.trade_id)
        self.log.at[t, "reason"] = "entry_cost_limit"
        return False

    @staticmethod
    def check_marks(t, portfolio, quotes):
        """Reject bad source clocks before they influence a risk decision."""
        held = quotes.loc[quotes.index.isin(portfolio.contract)]
        try:
            if not portfolio.contract.isin(held.index).all():
                raise ValueError("Missing held option quote")
            check_quote_times(held)
        except (KeyError, ValueError, TypeError) as exc:
            raise ModelPortfolioError(
                f"Equity stop mark at {t}: {exc}",
                portfolio.assign(timestamp=t, log_type_model="close"),
            ) from exc

    def liquidate(self, t, portfolio, data, spec, settlement, spot):
        """Require original contemporaneous quotes even when held marks may be carried.

        Return execution adjustments to the already marked P&L. Contract sizes
        are applied once. The closing trade has the opposite sign to the lot.
        """
        columns = ["trade_id", "contract", "allocated_size"]
        columns += [c for c in ("package_id", "leg_id", "roll_id") if c in portfolio]
        exits = portfolio[columns].copy().reset_index(drop=True)
        exits["timestamp"] = t
        exits["log_type_model"] = "close"
        exits["reason_code"] = self.log.at[t, "reason"]
        try:
            session = data.chain_ts_group_by_time.get_group(t)
            quotes = session.loc[session.contract.isin(exits.contract)]
            check_quote_times(quotes)
            quotes = quotes.set_index("contract")
            if not quotes.index.is_unique or not exits.contract.isin(quotes.index).all():
                raise ValueError("Missing or duplicate current exit quote")
            quotes = quotes.loc[exits.contract]
            if not (quotes.expiry > t).all():
                raise ValueError("Forced exit requires a live option")
            mark = quotes.mark_price.to_numpy(float)
            fx = quotes.usd_multiplier.to_numpy(float)
            if (
                not np.isfinite(mark).all()
                or (mark < 0).any()
                or not (np.isfinite(fx) & (fx > 0)).all()
            ):
                raise ValueError("Invalid exit mark or currency conversion")
            change = -portfolio.num_contracts.to_numpy(float)
            if settlement.uses_contract_size:
                change = change * quotes.contract_size.to_numpy(float)
            price = mark
            if spec.is_trade_at_bid_ask:
                bid, ask = quotes.bid_price.to_numpy(float), quotes.ask_price.to_numpy(float)
                if not ((bid > 0) & (ask >= bid) & np.isfinite(ask)).all():
                    raise ValueError("Invalid two-sided exit quote")
                price = np.where(change > 0, ask, bid)
        except (KeyError, AttributeError, TypeError, ValueError) as exc:
            raise ModelPortfolioError(f"Equity stop at {t}: {exc}", exits) from exc
        self.forced = exits
        costs = change * (mark - price) - abs(change) * price * (spec.traded_premium_charge or 0.0)
        usd = float(costs @ fx)
        return (usd / spot if settlement.uses_cash_accounting else float(costs.sum())), usd

    def actions(self, model):
        """Account for every validated instruction, including superseded closes."""
        adds = model.log_type_model.eq("add")
        refused = model.trade_id.isin(self.declined)
        reasons = pd.Series("", index=model.index)
        if self.stopped:
            later = model.timestamp > self.stop_time
            reasons.loc[later & adds] = "reentry_blocked"
            reasons.loc[model.timestamp.eq(self.stop_time) & adds] = "stop_on_roll"
            reasons.loc[later & ~adds] = "lot_already_closed"
            refused |= later | (model.timestamp.eq(self.stop_time) & adds)
        if self.declined:
            blocked = model.trade_id.isin(self.declined)
            reasons.loc[blocked & adds] = "entry_cost_limit"
        failed_entries = model.loc[refused & adds, "trade_id"]
        reasons.loc[~adds & model.trade_id.isin(failed_entries)] = "lot_never_opened"
        self.rejections = model.loc[refused].copy()
        self.rejections["status"] = "rejected"
        self.rejections["rejection_reason"] = reasons.loc[refused]
        executed = model.loc[~refused].copy()
        if self.forced is not None:
            executed["forced"] = False
            executed = pd.concat([executed, self.forced.assign(forced=True)], ignore_index=True)
        return executed.reset_index(drop=True)

    def attach(self, report):
        report.risk_policy = self.policy
        report.rejected_events = self.rejections
        report.risk_log = self.log
        self.log["stopped"] = False if not self.stopped else self.log.index >= self.stop_time
        self.log["rejected_orders"] = (
            self.rejections.groupby("timestamp").size().reindex(self.log.index, fill_value=0)
        )
        self.log["forced_lots"] = 0
        if self.forced is not None:
            self.log.at[self.stop_time, "forced_lots"] = len(self.forced)


def check_risk(report, agree):
    """Reconstruct the marked equity before trading from the independent statement."""
    x = report.account_ledger
    log = report.risk_log
    policy = report.risk_policy
    if not log.index.equals(x.index):
        raise ArithmeticError("Risk clock differs")
    reference = (
        x.opening_nav.cummax()
        if policy.reference == "high_water_mark"
        else pd.Series(x.opening_nav.iloc[0], index=x.index)
    )
    agree("equity reference", log.reference_nav, reference)
    agree("equity floor", log.floor_nav, reference * (1 - policy.equity_stop))
    agree(
        "marked equity",
        log.marked_nav,
        x.opening_nav + x.gross_option_pnl + x.gross_hedge_pnl + x.funding,
    )
    agree("hedge change", log.hedge_change, x.hedge_units.diff().fillna(0))
    for field in ("execution_pnl", "option_fee", "hedge_fee", "funding", "nav"):
        agree("risk " + field, log[field], x[field])
    stopped = log.stopped
    loss = log.marked_nav.le(log.floor_nav)
    hedge_limit = log.rebalance_nav.le(log.floor_nav)
    trigger = loss | hedge_limit
    prior_lock = stopped.shift(fill_value=False)
    if not stopped.equals(trigger.cummax()) or not log.reentry.eq(policy.reentry).all():
        raise ArithmeticError("Equity stop state differs from the recorded limit")
    expected = np.select(
        [prior_lock, loss, hedge_limit, log.projected_nav.le(log.floor_nav)],
        ["locked", "equity_stop", "hedge_cost_limit", "entry_cost_limit"],
        default="active",
    )
    if not log.reason.eq(expected).all():
        raise ArithmeticError("Incorrect risk decision")
    accepted = log.projected_nav.gt(log.floor_nav)
    agree("admitted order NAV", log.projected_nav[accepted], x.nav[accepted])
    if x.loc[stopped, ["gross_option_units", "hedge_units"]].ne(0).any().any():
        raise ArithmeticError("Equity stop did not flatten the account")
    events = report.model_event_log
    entry_times = events.loc[events.log_type_model.eq("add"), "timestamp"]
    if (
        not accepted.equals(pd.Series(x.index.isin(entry_times), index=x.index))
        or (accepted & stopped).any()
    ):
        raise ArithmeticError("Account entries differ from risk decisions")
    forced = events.loc[events.forced] if "forced" in events else events.iloc[:0]
    agree(
        "forced lots",
        log.forced_lots,
        forced.groupby("timestamp").size().reindex(x.index, fill_value=0),
    )
    agree(
        "rejected orders",
        log.rejected_orders,
        report.rejected_events.groupby("timestamp").size().reindex(x.index, fill_value=0),
    )
