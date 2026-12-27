"""Independent, deposit-currency account reconciliation from quotes and signed fills."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .account_report_data import DeltaHedging, PnlAccounting, PortfolioSizing, ReportData


@dataclass
class _Lot:
    contract: str
    count: float
    multiplier: float
    mark: float
    basis: float
    strike: float
    right: str

    @property
    def units(self):
        return self.count * self.multiplier


def _agree(label, actual, expected):
    a, b = np.asarray(actual, dtype=float), np.asarray(expected, dtype=float)
    if a.shape != b.shape or not (np.isfinite(a).all() and np.isfinite(b).all()):
        raise ArithmeticError(f"Invalid {label} in account statement")
    matches = np.isclose(a, b, rtol=5e-12, atol=1e-9)
    if not matches.all():
        i = int(np.argmax(~matches))
        raise ArithmeticError(f"Unbalanced {label} at row {i}: {a.flat[i]} versus {b.flat[i]}")


def _deposit(spec):
    return (
        spec.initial_deposit_coin
        if spec.pnl_accounting is PnlAccounting.COIN
        else spec.initial_deposit_usd
    )


def _mark(quote, usd):
    return quote.mark_price * (quote.usd_multiplier if usd else 1.0)


def _option_statement(report, data, entries, policy):
    """Rebuild inventory and premium cash independently of evaluate_portfolio_pnl."""
    spec = report.account_specs
    usd = spec.pnl_accounting is PnlAccounting.USD
    entry_fills = {lot.trade_id: lot for frame in entries for lot in frame.itertuples(index=False)}
    events = report.model_event_log
    by_time = {}
    for event in events.itertuples(index=False):
        by_time.setdefault(event.timestamp, []).append(event)
    positions = {}
    rows, details = [], []
    deferred = 0.0
    for t, spot in report.spot_price.items():
        quotes = data.get_time_slice(timestamp=t)
        actions = by_time.get(t, ())
        session = not quotes.empty or bool(actions)
        if session:
            deferred = 0.0
        premium = gross_cash = execution = fees = realized = 0.0
        for event in actions:
            key = event.trade_id
            adding = event.log_type_model == "add"
            if adding:
                quote = quotes.loc[event.contract]
                actual = entry_fills[key]
                actual_price = actual.execution_price_usd if usd else actual.execution_price_coin
                multiplier = float(quote.contract_size) if policy.uses_contract_size else 1.0
                lot = _Lot(
                    event.contract,
                    actual.num_contracts,
                    multiplier,
                    _mark(quote, usd),
                    actual_price,
                    quote.strike,
                    quote.optiontype,
                )
                positions[key] = lot
                price = lot.mark
                if spec.is_trade_at_bid_ask:
                    raw = quote.ask_price if lot.count > 0 else quote.bid_price
                    price = raw * (quote.usd_multiplier if usd else 1.0)
                fee = abs(lot.units) * price * (spec.traded_premium_charge or 0.0)
                _agree(
                    f"entry premium for {key}", lot.units * actual_price, lot.units * price + fee
                )
                change = lot.units
                if report.historical:
                    deferred += fee - change * (lot.mark - price)
            else:
                lot = positions.pop(key)
                forced = getattr(event, "forced", False)
                if policy.uses_cash_intrinsic_settlement and not forced:
                    sign = 1 if lot.right == "C" else -1
                    lot.mark = max(sign * (spot - lot.strike), 0.0)
                else:
                    lot.mark = _mark(quotes.loc[lot.contract], usd)
                price = lot.mark
                fee = 0.0
                change = -lot.units
                if forced:
                    if spec.is_trade_at_bid_ask:
                        quote = quotes.loc[lot.contract]
                        raw = quote.ask_price if change > 0 else quote.bid_price
                        price = raw * (quote.usd_multiplier if usd else 1.0)
                    fee = abs(change) * price * (spec.traded_premium_charge or 0.0)
                realized += lot.units * (price - lot.basis) - fee
            _agree(f"signed contracts for {key}", event.num_contracts, lot.count)
            slip = change * (lot.mark - price)
            cash = -change * price - fee
            premium += cash
            gross_cash -= change * lot.mark
            execution += slip
            fees += fee
            details.append(
                (lot.multiplier, lot.units, lot.units * spot, lot.mark, price, slip, fee, cash)
            )

        # The replay has already checked the allowed age of carried marks.
        # A partial option session can carry an earlier mark only for a held lot.
        for lot in positions.values():
            if lot.contract in quotes.index:
                lot.mark = _mark(quotes.loc[lot.contract], usd)
        value = sum(lot.units * lot.mark for lot in positions.values())
        net = sum(lot.units for lot in positions.values())
        gross = sum(abs(lot.units) for lot in positions.values())
        rows.append(
            (session, value, net, gross, premium, gross_cash, realized, execution, fees, deferred)
        )

    fields = [
        "contract_multiplier",
        "position_units",
        "exposure_usd",
        "mark",
        "fill_price",
        "execution_pnl",
        "option_fee",
        "premium_cash",
    ]
    events[fields] = pd.DataFrame(details, columns=fields, index=events.index, dtype=float)
    return pd.DataFrame(
        rows,
        index=report.spot_price.index,
        columns=[
            "option_session",
            "option_value",
            "net_option_units",
            "gross_option_units",
            "premium_cash",
            "mark_cash",
            "realized",
            "execution_pnl",
            "option_fee",
            "deferred_entry",
        ],
    )


def reconcile_account(report, data, entries, policy, hedge_price, funding_rate, hourly):
    """Fund options with premium cash. Shares consume cash, perpetuals vary in cash."""
    spec = report.account_specs
    initial = _deposit(spec)
    x = _option_statement(report, data, entries, policy)
    x.attrs["currency"] = spec.pnl_accounting.value
    x.attrs["settlement_policy"] = policy.value
    spot = report.spot_price
    x["gross_option_pnl"] = x.option_value.diff().fillna(0) + x.mark_cash
    x["invested"] = report.invested_coin_position
    x["hedge_units"] = report.portfolio_delta_hedge_coin
    x["hedge_price"] = hedge_price
    x["hedge_notional_usd"] = x.hedge_units * hedge_price
    held = x.hedge_units.shift(fill_value=0.0)
    traded = x.hedge_units - held
    usd = spec.pnl_accounting is PnlAccounting.USD
    x["hedge_fee"] = traded.abs() * spec.delta_trc_volume * (hedge_price if usd else 1.0)
    x["funding_rate"] = 0.0
    if policy.uses_cash_accounting:
        x["gross_hedge_pnl"] = held * spot.diff().fillna(0)
        x["hedge_value"] = x.hedge_units * spot
        x["hedge_cash"] = -traded * spot
    else:
        fx = spot if usd else 1.0
        x["gross_hedge_pnl"] = held * hedge_price.diff().fillna(0) / hedge_price * fx
        x["hedge_value"] = 0.0
        x["hedge_cash"] = x.gross_hedge_pnl
        if spec.delta_hedging is DeltaHedging.DYNAMIC:
            x["funding_rate"] = (
                funding_rate if hourly else funding_rate.where(x.option_session, 0.0)
            )
    x["funding"] = -held * x.funding_rate * (spot if usd else 1.0)
    x["cash"] = (
        initial + (x.premium_cash + x.hedge_cash - x.hedge_fee + x.funding).cumsum() - x.invested
    )
    x["nav"] = x.cash + x.invested + x.option_value + x.hedge_value + x.deferred_entry
    x["opening_nav"] = x.nav.shift(fill_value=initial)
    report.account_ledger = x
    if report.risk_policy is not None:
        log = report.risk_log
        log["hedge_change"] = traded
        for field in ("execution_pnl", "option_fee", "hedge_fee", "funding", "nav"):
            log[field] = x[field]
    report.check_accounting()


def _check_lots(report, x):
    events = report.model_event_log
    adds = events.log_type_model.eq("add")
    signs = np.where(adds, 1.0, -1.0)
    units = events.num_contracts * events.contract_multiplier
    if (
        not events.status.eq("executed").all()
        or not events.log_type_model.isin(["add", "close"]).all()
    ):
        raise ArithmeticError("Unexpected execution status")
    # Compute the sizing base from beginning equity and current marks,
    # independently of the engine's provisional NAV and order sizing helper.
    spec = report.account_specs
    sizing = spec.portfolio_sizing
    if sizing is PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL:
        scale = pd.Series(spec.trade_level_coin, index=x.index)
    elif sizing is PortfolioSizing.USD_CONSTANT_TRADE_LEVEL:
        scale = spec.trade_level_usd / report.spot_price
    elif sizing is PortfolioSizing.REINVESTED_COIN_LEVEL:
        scale = x.invested
    else:
        scale = x.opening_nav + x.gross_option_pnl + x.gross_hedge_pnl
        if report.historical:
            scale = scale - x.deferred_entry.shift(fill_value=0.0)
        else:
            scale = scale + x.funding
        if sizing is PortfolioSizing.USD_NAV_LEVEL:
            scale = scale / report.spot_price
    opened = events.loc[adds].set_index("trade_id")
    closed = events.loc[~adds].set_index("trade_id")
    if (
        not opened.index.is_unique
        or not closed.index.is_unique
        or not closed.index.isin(opened.index).all()
    ):
        raise ArithmeticError("Incorrect lot identity")
    initial = opened.reindex(closed.index)
    if (
        not initial.contract.equals(closed.contract)
        or (initial.timestamp >= closed.timestamp).any()
    ):
        raise ArithmeticError("Incorrect closing lot")
    _agree("close allocation", closed.allocated_size, initial.allocated_size)
    _agree("whole-lot close", closed.num_contracts, initial.num_contracts)
    _agree(
        "sizing",
        opened.position_units,
        opened.allocated_size * scale.reindex(opened.timestamp).to_numpy(),
    )
    _agree("position units", events.position_units, units)
    _agree(
        "signed exposure",
        events.exposure_usd,
        units * report.spot_price.reindex(events.timestamp).to_numpy(),
    )
    _agree(
        "execution price", events.execution_pnl, signs * units * (events.mark - events.fill_price)
    )
    _agree(
        "premium fee",
        events.option_fee,
        np.where(
            adds | events.get("forced", False),
            units.abs() * events.fill_price * (report.account_specs.traded_premium_charge or 0.0),
            0.0,
        ),
    )
    _agree(
        "premium cash", events.premium_cash, -signs * units * events.fill_price - events.option_fee
    )

    def totals(values):
        return values.groupby(events.timestamp).sum().reindex(x.index, fill_value=0.0)

    _agree("net lots", x.net_option_units, totals(units * signs).cumsum())
    _agree("gross lots", x.gross_option_units, totals(units.abs() * signs).cumsum())
    _agree("signed mark flows", x.mark_cash, totals(-signs * units * events.mark))
    for field in ("premium_cash", "execution_pnl", "option_fee"):
        _agree(field, x[field], totals(events[field]))


def check_accounting(report: ReportData):
    """Fail on any imbalance, including a compensating error that leaves final NAV unchanged."""
    x = report.account_ledger
    if x is None:
        raise ValueError("Use the public account replay to build an account ledger")
    spec = report.account_specs
    usd = spec.pnl_accounting is PnlAccounting.USD
    pnl = report.pnl_usd if usd else report.pnl_coin
    if not x.index.equals(pnl.index) or not x.index.equals(report.spot_price.index):
        raise ArithmeticError("Account clocks differ")
    initial = _deposit(spec)
    _check_lots(report, x)
    _agree("opening equity", x.opening_nav, pnl.portfolio_nav.shift(fill_value=initial))
    _agree("option value", x.option_value, report.option_value)
    _agree("gross option P&L", x.gross_option_pnl, x.option_value.diff().fillna(0) + x.mark_cash)
    _agree("invested units", x.invested, report.invested_coin_position)
    _agree("hedge units", x.hedge_units, report.portfolio_delta_hedge_coin)
    _agree("hedge notional", x.hedge_notional_usd, x.hedge_units * x.hedge_price)
    _agree("hedge fee", x.hedge_fee, pnl.delta_tr_costs)
    _agree("funding", x.funding, pnl.delta_funding_costs)
    _agree(
        "funding exposure",
        x.funding,
        -x.hedge_units.shift(fill_value=0.0) * x.funding_rate * (report.spot_price if usd else 1.0),
    )
    _agree("gross hedge P&L", x.gross_hedge_pnl, x.hedge_cash + x.hedge_value.diff().fillna(0))
    net_hedge = x.gross_hedge_pnl - x.hedge_fee + x.funding
    net_option = (
        x.gross_option_pnl + x.execution_pnl - x.option_fee + x.deferred_entry.diff().fillna(0)
    )
    _agree("cumulative hedge P&L", net_hedge.cumsum(), pnl.cum_delta_pnl)
    reinvested = (
        x.invested - initial
        if spec.portfolio_sizing is PortfolioSizing.REINVESTED_COIN_LEVEL
        else 0.0
    )
    _agree("realized options", x.realized.cumsum(), pnl.cum_option_realised_pnl + reinvested)
    _agree("total option P&L", net_option.cumsum(), pnl.cum_option_total_pnl + reinvested)
    _agree("open option P&L", net_option.cumsum() - x.realized.cumsum(), pnl.option_mtm_pnl)
    _agree("portfolio P&L", x.nav - initial, pnl.cum_portfolio_total_pnl + reinvested)
    cash = initial + (x.premium_cash + x.hedge_cash + x.funding - x.hedge_fee).cumsum() - x.invested
    _agree("cash", x.cash, cash)
    _agree(
        "balance sheet",
        x.nav,
        x.cash + x.invested + x.option_value + x.hedge_value + x.deferred_entry,
    )
    _agree("event P&L", x.nav, x.opening_nav + net_option + net_hedge)
    _agree("ending NAV", x.nav, pnl.portfolio_nav)
    if report.risk_policy is not None:
        from .account_risk import check_risk

        check_risk(report, _agree)
