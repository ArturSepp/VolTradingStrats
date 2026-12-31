"""Lesson 10. Follow one inverse call and its perpetual hedge to expiry."""

from enum import Enum
from typing import NamedTuple

import numpy as np
import pandas as pd
import qis
from option_chain_analytics import OptionsDataDFs, generate_simulated_options_data
from option_chain_analytics.deribit_history import DeribitHistory

import vol_trading_strats as vts


class Study(NamedTuple):
    """Unrounded coin flows, actual executions and per-scenario totals."""

    hourly: pd.DataFrame
    lots: pd.DataFrame
    totals: pd.DataFrame
    source: str


def linear_sign_check():
    """First-order USD changes for one long unit, delta 0.5 and a USD 2 rise."""
    delta, move = 0.5, 2.
    return delta * move, -delta * move


def simulated_panel() -> OptionsDataDFs:
    """One deterministic BTC call, flat 60% annual IV, ACT/365 and zero carry."""
    clock = pd.date_range("2024-01-12 03:00", periods=6, freq="h", tz="UTC")
    spot = pd.Series([100., 100., 102., 101., 99., 101.], index=clock)
    market = pd.DataFrame(dict(
        close=spot, mark_price=[100., 100.2, 102.1, 101.2, 99.1, 101.],
        interest_1h=[0., 0., 0.0001, -0.0002, 0., 0.00015],
        perp_observed=True, funding_proxy=False,
    ), index=clock)
    panel = generate_simulated_options_data(
        ticker="BTC", value_times=clock[1:-1], expiries=[clock[-1]],
        spot_prices=spot.iloc[1:-1].tolist(), strike_multipliers=[1.],
        contract_size=1., base_vol=0.60, skew=0., term_slope=0., rate=0., dividend_yield=0.,
    )
    quotes = panel.chain_ts
    call = quotes.loc[quotes.optiontype == "C", [
        "exchange_time", "expiry", "contract", "strike", "optiontype", "contract_size",
        "mark_price", "forward_price", "usd_multiplier", "delta", "gamma", "theta", "vega",
    ]].copy()
    # OCA vanilla prices are in USD. Each inverse mark is in coin per underlying unit.
    call["usd_multiplier"] = call.forward_price
    call["mark_price"] /= call.forward_price
    # Only the simulation generates a settlement mark. No hedge remains after close.
    fixing = spot.iloc[-1]
    terminal = call.tail(1).assign(
        exchange_time=clock[-1], forward_price=fixing, usd_multiplier=fixing,
        mark_price=lambda x: (fixing - x.strike).clip(lower=0.) / fixing,
        delta=np.nan, gamma=np.nan, theta=np.nan, vega=np.nan,
    )
    return OptionsDataDFs(pd.concat([call, terminal], ignore_index=True), market, "BTC")


def _require(frame, *fields):
    if not isinstance(frame, pd.DataFrame):
        raise ValueError(f"Missing table for {fields}")
    missing = set(fields).difference(frame.columns)
    if missing or not frame.columns.is_unique:
        raise ValueError(f"Missing fields {sorted(missing)} or duplicate columns")


def _utc(series, field):
    if (not isinstance(series.dtype, pd.DatetimeTZDtype)
            or str(series.dtype.tz) != "UTC" or series.isna().any()):
        raise ValueError(f"{field} requires complete UTC timestamps")


def _observed(history, contract):
    """Retain the generation and match each requested mark to its observation."""
    if not isinstance(history, DeribitHistory) or history.ticker not in ("BTC", "ETH"):
        raise ValueError("Supply BTC or ETH DeribitHistory")
    if not isinstance(contract, str) or not contract.strip():
        raise ValueError("Name the call contract explicitly")
    header = history.manifest.get("header") if isinstance(history.manifest, dict) else None
    if (not isinstance(header, dict) or not header.get("generation")
            or header.get("ticker") != history.ticker):
        raise ValueError("Missing or inconsistent ticker and generation")
    settings = header.get("settings")
    units = settings.get("units") if isinstance(settings, dict) else None
    required = dict(price="coin", index="USD", forward="USD", multiplier="forward",
                    interest_1h="decimal_interval_ending")
    if not isinstance(units, dict) or any(units.get(k) != v for k, v in required.items()):
        raise ValueError("Require coin marks, USD prices and decimal ending-hour funding")
    sizes = units.get("contract_size")
    size = sizes.get(history.ticker) if isinstance(sizes, dict) else None
    _require(history.chain_ts, "exchange_time", "contract", "contract_size")
    _require(history.provenance, "exchange_time", "contract", "ticker", "estimated",
             "source_time", "forward_source")
    quotes = history.chain_ts.loc[history.chain_ts.contract == contract].copy()
    trace = history.provenance.loc[history.provenance.contract == contract]
    if quotes.empty or trace.empty or not trace.ticker.eq(history.ticker).fillna(False).all():
        raise ValueError(f"Missing quotes or provenance for {contract}")
    if (type(size) not in (int, float) or not np.isfinite(size) or size <= 0
            or not quotes.contract_size.eq(size).fillna(False).all()):
        raise ValueError("Missing or inconsistent contract size")
    _utc(quotes.exchange_time, "exchange_time")
    for field in ("exchange_time", "source_time", "forward_source"):
        _utc(trace[field], field)
    if trace.exchange_time.duplicated().any() or quotes.exchange_time.duplicated().any():
        raise ValueError(f"Duplicate observation for {contract}")
    if set(trace.exchange_time) != set(quotes.exchange_time):
        raise ValueError(f"Unmatched provenance for {contract}")
    if not pd.api.types.is_bool_dtype(trace.estimated) or trace.estimated.fillna(True).any():
        raise ValueError(f"Estimated marks cannot supply observed quotes for {contract}")
    if ((trace.source_time != trace.exchange_time).any()
            or (trace.forward_source > trace.exchange_time).any()):
        raise ValueError(f"Require current quotes and no future forward for {contract}")
    source = f"{history.ticker} generation {header['generation']} | supplied call only"
    _require(history.spot_data, "close", "mark_price", "interest_1h")
    return OptionsDataDFs(quotes, history.spot_data.copy(), history.ticker), source


def _validate(data):
    """Check original observations before an accessor can align or carry a price."""
    m, x = data.spot_data, data.chain_ts
    _require(m, "close", "mark_price", "perp_observed", "interest_1h", "funding_proxy")
    clock = m.index
    _utc(clock, "market clock")
    if (len(clock) < 3 or clock[0] != clock[0].floor("h")
            or not (clock[1:] - clock[:-1] == pd.Timedelta(hours=1)).all()):
        raise ValueError("Require consecutive UTC hours including a seed, entry and expiry")
    for field, expected in (("perp_observed", True), ("funding_proxy", False)):
        if not pd.api.types.is_bool_dtype(m[field]) or not m[field].eq(expected).fillna(False).all():
            raise ValueError(f"Require {field}={expected} for every hour")
    for field, raw in (("close", "index_price"), ("mark_price", "perp_mark_price")):
        if raw in m and not m[raw].eq(m[field]).fillna(False).all():
            raise ValueError(f"Inconsistent observed {raw}")
    for field in ("close", "mark_price", "interest_1h"):
        if not pd.api.types.is_numeric_dtype(m[field]) or pd.api.types.is_bool_dtype(m[field]):
            raise ValueError(f"Require numeric market {field}")
        values = m[field].to_numpy(dtype=float)
        if not np.isfinite(values).all() or (field != "interest_1h" and (values <= 0).any()):
            raise ValueError(f"Missing or invalid market {field}")
    _require(x, "exchange_time", "expiry", "strike", "optiontype", "mark_price",
             "forward_price", "usd_multiplier", "delta", "gamma", "theta", "vega")
    _utc(x.expiry, "expiry")
    if (not x.expiry.eq(clock[-1]).all() or not x.optiontype.eq("C").fillna(False).all()
            or x.strike.nunique(dropna=False) != 1):
        raise ValueError("Require one stable call expiring at the final hour")
    times = pd.DatetimeIndex(x.exchange_time).sort_values()
    if clock[-1] not in times:
        raise ValueError(f"Missing terminal option mark for {x.contract.iloc[0]} at {clock[-1]}")
    if list(times) != list(clock[1:]):
        raise ValueError("Require one option observation per hour from entry to expiry")
    for field in ("strike", "forward_price", "usd_multiplier", "mark_price"):
        values = x[field].to_numpy(dtype=float)
        invalid = values < 0 if field == "mark_price" else values <= 0
        if not np.isfinite(values).all() or invalid.any():
            raise ValueError(f"Invalid option {field}")
    if not x.usd_multiplier.eq(x.forward_price).all():
        raise ValueError("Require the dated forward as USD multiplier")
    active = x[x.exchange_time < x.expiry]
    if active.mark_price.le(0).any() or not active.delta.between(0, 1).fillna(False).all():
        raise ValueError("Require positive live marks and valid call delta")
    # Dynamic account replay reports the live Greeks even for a single call.
    if not np.isfinite(active[["gamma", "theta", "vega"]].to_numpy(dtype=float)).all():
        raise ValueError("Missing live option Greeks")


def _replay(data, quantity, dynamic, paid):
    market = data.spot_data
    clock = market.index
    contract = data.chain_ts.contract.iloc[0]
    model = pd.DataFrame([
        (clock[1], "add", "call", contract, quantity),
        (clock[-1], "close", "call", contract, quantity),
    ], columns=vts.MODEL_PORTFOLIO_COLUMNS)
    spec = vts.AccountSpecs(
        pnl_accounting=vts.PnlAccounting.COIN, initial_deposit_coin=1., trade_level_coin=1.,
        portfolio_sizing=vts.PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL,
        delta_type=vts.DeltaType.NET_MARKED,
        delta_hedging=vts.DeltaHedging.DYNAMIC if dynamic else vts.DeltaHedging.NONE,
        traded_premium_charge=0.005 if paid else 0., delta_trc_volume=0.00035 if paid else 0.,
    )
    # The zero-cost counterfactual explicitly turns off funding as well as both fees.
    rates = market.interest_1h if paid else pd.Series(0., index=clock)
    return vts.backtest_account_portfolio(
        data, model_portfolio=model, account_specs=spec,
        settlement_policy=vts.OptionSettlementPolicy.CRYPTO_EXPIRY_MARK,
        account_portfolio_event_freq="h", time_period=qis.TimePeriod(clock[0], clock[-1]),
        use_forward_delta=True, realized_funding=rates if dynamic else None,
    )


def calculate(history: DeribitHistory | None = None, *, contract: str | None = None) -> Study:
    """Compare one long and one short call on the same path, with and without a hedge."""
    if history is None:
        if contract is not None:
            raise ValueError("Supply history when specifying a contract")
        data = simulated_panel()
        source = "Synthetic BTC | 60% annual IV | ACT/365 | zero carry"
    else:
        data, source = _observed(history, contract)
    _validate(data)
    marks = data.chain_ts.set_index("exchange_time")
    hourly, lots, totals = {}, {}, {}
    for side, quantity in (("long", 1.), ("short", -1.)):
        for policy in ("unhedged", "dynamic"):
            for costs in ("zero_cost", "paid"):
                key = side, policy, costs
                report = _replay(data, quantity, policy == "dynamic", costs == "paid")
                x = report.account_ledger
                # With net marked delta the target is -q * (delta - mark) * F / P.
                # Each hour earns P&L on the previous target, including the last hour.
                table = x[["gross_option_pnl", "gross_hedge_pnl", "funding", "execution_pnl",
                           "option_fee", "hedge_fee", "hedge_units", "nav"]].copy()
                table["held"] = x.hedge_units.shift(fill_value=0.)
                table["spot"] = report.spot_price
                table["perp"] = x.hedge_price
                table["rate"] = x.funding_rate
                table["premium"] = marks.mark_price
                table["delta"] = marks.delta
                table["forward"] = marks.forward_price
                table["fees"] = x.option_fee + x.hedge_fee
                table["net"] = x.nav.diff().fillna(0.)
                hourly[key] = table
                lots[key] = report.model_event_log
                totals[key] = dict(
                    option=x.gross_option_pnl.sum(), hedge=x.gross_hedge_pnl.sum(),
                    funding=x.funding.sum(), execution=x.execution_pnl.sum(),
                    fees=table.fees.sum(),
                    net=x.nav.iloc[-1] - x.nav.iloc[0], final_nav=x.nav.iloc[-1],
                )
    levels = ["side", "hedge_policy", "costs"]
    summary = pd.DataFrame.from_dict(totals, orient="index")
    summary.index.names = levels
    return Study(
        pd.concat(hourly, names=levels + ["timestamp"]).sort_index(),
        pd.concat(lots, names=levels + ["event"]).sort_index(),
        summary, source,
    )


class Locals(Enum):
    DELTA_HEDGE = 1


def run_local(local: Locals):
    if local is not Locals.DELTA_HEDGE:
        raise ValueError(f"Unknown local case: {local}")
    option, hedge = linear_sign_check()
    print(f"Linear check | delta 0.5, spot +USD 2 | option {option:+g} USD | hedge {hedge:+g} USD")
    study = calculate()
    print(study.source)
    print("Inverse call on 1 BTC | hourly UTC | start with 1 BTC | mark fills and expiry mark")
    print("Hedge in BTC = -signed units * (delta - coin premium) * forward / perpetual")
    print("Paid case | 0.5% entry premium fee | 3.5 bp hedge turnover fee | signed hourly funding")
    print("Zero cost excludes fees and funding. Discrete hedging leaves a residual.")
    print("\nLong call, dynamic hedge, paid case | held before rebalance, hedge_units after")
    fields = ["held", "gross_option_pnl", "gross_hedge_pnl", "funding", "fees", "net", "hedge_units"]
    example = study.hourly.loc[("long", "dynamic", "paid"), fields]
    print(example.to_string(float_format="{:.7f}".format))
    print("\nTotals in BTC | subtract positive fees once")
    print(study.totals.to_string(float_format="{:.7f}".format))


if __name__ == "__main__":
    run_local(local=Locals.DELTA_HEDGE)
