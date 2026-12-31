"""Lesson 9. Size the same weekly inverse straddles in coin and USD."""

from enum import Enum
from typing import NamedTuple

import numpy as np
import pandas as pd
import qis
from option_chain_analytics import OptionsDataDFs, generate_simulated_options_data
from option_chain_analytics.deribit_history import DeribitHistory

import vol_trading_strats as vts


class Comparison(NamedTuple):
    """Instructions, executed lots, full wealth paths and simple returns."""

    model: pd.DataFrame
    lots: pd.DataFrame
    wealth: pd.DataFrame
    returns: pd.DataFrame
    source: str


def simulated_panel() -> OptionsDataDFs:
    """Five Friday fixings. Generate a fixed strike grid with flat 60% annual IV."""
    clock = pd.date_range("2023-12-29 08:00", periods=5, freq="W-FRI", tz="UTC")
    spot = pd.Series([100., 100., 120., 115., 117.], index=clock)
    panel = generate_simulated_options_data(
        ticker="BTC", value_times=clock[1:-1], expiries=clock[2:],
        spot_prices=spot.iloc[1:-1].tolist(), strike_multipliers=np.arange(80, 131, 5) / 100,
        contract_size=1., base_vol=0.60, skew=0., term_slope=0., rate=0., dividend_yield=0.,
    )
    # OCA's vanilla premiums are in USD. With zero carry F = S. Quote per coin.
    x = panel.chain_ts
    x = x.loc[x.expiry - x.exchange_time == pd.Timedelta(weeks=1), [
        "exchange_time", "expiry", "contract", "strike", "optiontype", "contract_size",
        "mark_price", "forward_price", "usd_multiplier", "delta", "gamma", "vega", "theta",
    ]].copy()
    x["usd_multiplier"] = x.forward_price
    x["mark_price"] /= x.forward_price

    # Synthetic settlement only. Each strike uses spot first available at its own expiry.
    terminal = x.copy()
    terminal["exchange_time"] = terminal.expiry
    fixing = terminal.expiry.map(spot)
    terminal["forward_price"] = terminal["usd_multiplier"] = fixing
    sign = np.where(terminal.optiontype == "C", 1., -1.)
    terminal["mark_price"] = (sign * (fixing - terminal.strike)).clip(lower=0.) / fixing
    terminal[["delta", "gamma", "vega", "theta"]] = np.nan
    chain = pd.concat([x, terminal], ignore_index=True).sort_values("exchange_time", kind="stable")
    market = pd.DataFrame(dict(close=spot, mark_price=spot, perp_observed=True))
    return OptionsDataDFs(chain_ts=chain, spot_data=market, ticker="BTC")


def _require(frame, *columns):
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError(f"Missing observation table with fields {columns}")
    missing = set(columns).difference(frame.columns)
    if not frame.columns.is_unique or missing:
        raise ValueError(f"Duplicate columns or missing fields {sorted(missing)}")


def _utc(times, field):
    if (not isinstance(times.dtype, pd.DatetimeTZDtype)
            or str(times.dtype.tz) != "UTC" or times.isna().any()):
        raise ValueError(f"{field} needs complete UTC timestamps")


def _observations(history):
    """Require a named generation and one contemporaneous observation per quote."""
    if not isinstance(history, DeribitHistory) or history.ticker not in ("BTC", "ETH"):
        raise ValueError("Supply BTC or ETH DeribitHistory with provenance")
    if not isinstance(history.manifest, dict) or not isinstance(history.manifest.get("header"), dict):
        raise ValueError("Missing or corrupt history manifest")
    header = history.manifest["header"]
    ticker = history.ticker
    if header.get("ticker") != ticker or not header.get("generation"):
        raise ValueError("Missing or inconsistent ticker and generation")
    settings = header.get("settings")
    units = settings.get("units") if isinstance(settings, dict) else None
    expected = dict(price="coin", index="USD", forward="USD", multiplier="forward")
    if not isinstance(units, dict) or any(units.get(k) != v for k, v in expected.items()):
        raise ValueError("Require inverse coin premiums, USD prices and forward multiplier")
    sizes = units.get("contract_size")
    size = sizes.get(ticker) if isinstance(sizes, dict) else None
    x = history.chain_ts
    _require(x, "exchange_time", "contract", "contract_size")
    if (type(size) not in (int, float) or not np.isfinite(size) or size <= 0
            or not x.contract_size.eq(size).fillna(False).all()):
        raise ValueError("Missing or inconsistent contract size")
    trace = history.provenance
    keys = ["exchange_time", "contract"]
    _require(trace, *keys, "ticker", "estimated", "source_time", "forward_source")
    for field in ("exchange_time", "source_time", "forward_source"):
        _utc(trace[field], field)
    _utc(x.exchange_time, "exchange_time")
    if trace.empty or not trace.ticker.eq(ticker).fillna(False).all():
        raise ValueError("Missing or inconsistent quote provenance")
    if trace.duplicated(keys).any() or x.duplicated(keys).any():
        raise ValueError("Duplicate quote or provenance key")
    joined = x[keys].merge(trace[keys], how="outer", indicator=True)
    if not joined["_merge"].eq("both").all():
        raise ValueError("Quote and provenance keys differ")
    if not pd.api.types.is_bool_dtype(trace.estimated) or trace.estimated.fillna(True).any():
        raise ValueError("Estimated marks cannot supply observed entry and expiry quotes")
    if ((trace.source_time != trace.exchange_time).any()
            or (trace.forward_source > trace.exchange_time).any()):
        raise ValueError("Require current quotes and no future forward source")
    data = OptionsDataDFs(**history.as_options_data())
    return data, f"{ticker} generation {header['generation']} | nearest supplied strike only"


def _schedule(data):
    market, x = data.spot_data, data.chain_ts
    _require(market, "close", "mark_price", "perp_observed")
    idx = market.index
    _utc(idx, "market clock")
    if idx.empty or not idx.is_unique or not idx.is_monotonic_increasing:
        raise ValueError("Require an ordered market clock without gaps or duplicates")
    clock = pd.date_range(idx[0], idx[-1], freq="W-FRI")
    if (len(clock) < 5 or clock[0] != idx[0] or clock[-1] != idx[-1]
            or clock[0] != clock[0].normalize() + pd.Timedelta(hours=8)):
        raise ValueError("Need a seed and at least four further Fridays at 08:00 UTC")
    if not clock.isin(idx).all():
        raise ValueError("Missing Friday market observation")
    market = market.loc[clock].copy()
    if (not pd.api.types.is_bool_dtype(market.perp_observed)
            or not market.perp_observed.fillna(False).all()):
        raise ValueError("Missing observed perpetual mark")
    _require(x, "exchange_time", "expiry", "contract", "strike", "optiontype", "contract_size",
             "mark_price", "forward_price", "usd_multiplier")
    _utc(x.exchange_time, "exchange_time")
    _utc(x.expiry, "expiry")
    for frame, fields in [(market, ["close", "mark_price"]),
                          (x, ["strike", "contract_size", "forward_price", "usd_multiplier"])]:
        for field in fields:
            values = frame[field].to_numpy(dtype=float)
            if not np.isfinite(values).all() or (values <= 0).any():
                raise ValueError(f"Invalid {field}")
    if not x.usd_multiplier.eq(x.forward_price).all():
        raise ValueError("Expected the dated forward as USD multiplier")
    if x.duplicated(["exchange_time", "contract"]).any():
        raise ValueError("Duplicate option quote")
    if (not x.optiontype.isin(["P", "C"]).all()
            or not x.contract.map(lambda c: isinstance(c, str) and bool(c.strip())).all()):
        raise ValueError("Missing option right or identifier")
    if x.groupby("contract")[["expiry", "strike", "optiontype"]].nunique().gt(1).any().any():
        raise ValueError("Contract identity changed")
    marks = x.mark_price.to_numpy(dtype=float)
    if not np.isfinite(marks).all() or (marks < 0).any():
        raise ValueError("Invalid option mark")
    # The unhedged replay accepts unavailable Greeks, but expects the OCA columns.
    x = x.copy()
    for field in ("delta", "gamma", "vega", "theta"):
        if field not in x:
            x[field] = np.nan
    return OptionsDataDFs(chain_ts=x, spot_data=market, ticker=data.ticker)


def _instructions(data):
    """Choose one strike per Friday from current observations only."""
    x = data.chain_ts
    market = data.spot_data
    clock = market.index
    rows = []
    for week, (entry, expiry) in enumerate(zip(clock[1:-1], clock[2:]), 1):
        quotes = x[(x.exchange_time == entry) & (x.expiry == expiry)]
        if quotes.empty:
            raise ValueError(f"Missing weekly expiry at {entry}")
        spot = market.at[entry, "close"]
        strike = min(quotes.strike, key=lambda k: (abs(k - spot), k))
        pair = quotes[quotes.strike == strike]
        if sorted(pair.optiontype) != ["C", "P"] or (pair.mark_price <= 0).any():
            raise ValueError(f"Need one positive call and put mark at {entry} strike {strike}")
        for right in ("P", "C"):
            symbol = pair.loc[pair.optiontype == right, "contract"].item()
            lot = (f"{week}-{right}", symbol, -0.5)
            rows.append((entry, "add", *lot))
            rows.append((expiry, "close", *lot))
    model = pd.DataFrame(rows, columns=vts.MODEL_PORTFOLIO_COLUMNS)
    # The same clock can close two old lots before opening two new ones.
    return model.sort_values("timestamp", kind="stable", ignore_index=True)


def _accounts(initial_spot):
    size = vts.PortfolioSizing
    for mode, coin, fixed in (
        (size.COIN_CONSTANT_TRADE_LEVEL, True, True),
        (size.COIN_NAV_LEVEL, True, False),
        (size.USD_CONSTANT_TRADE_LEVEL, False, True),
        (size.USD_NAV_LEVEL, False, False),
    ):
        yield vts.AccountSpecs(
            portfolio_sizing=mode,
            pnl_accounting=vts.PnlAccounting.COIN if coin else vts.PnlAccounting.USD,
            initial_deposit_coin=1. if coin else None,
            trade_level_coin=1. if coin and fixed else None,
            initial_deposit_usd=None if coin else initial_spot,
            trade_level_usd=initial_spot if not coin and fixed else None,
            delta_hedging=vts.DeltaHedging.NONE, traded_premium_charge=0.005,
        )


def calculate(history: DeribitHistory | None = None) -> Comparison:
    """Replay one short pair per week. Supply observed OCA quotes or use the offline path."""
    if history is None:
        panel, source = simulated_panel(), "Generated BTC | flat 60% IV | zero rates and carry"
    else:
        panel, source = _observations(history)
    data = _schedule(panel)
    model = _instructions(data)
    clock = data.spot_data.index
    lots, wealth, returns = {}, {}, {}
    for spec in _accounts(data.spot_data.close.iloc[0]):
        name = spec.portfolio_sizing.name
        report = vts.backtest_account_portfolio(
            data, model_portfolio=model.copy(deep=True), account_specs=spec,
            settlement_policy=vts.OptionSettlementPolicy.CRYPTO_EXPIRY_MARK,
            account_portfolio_event_freq="W-FRI", hour_offset=8,
            time_period=qis.TimePeriod(clock[0], clock[-1]),
        )
        ledger = report.account_ledger
        spot = report.spot_price
        if list(ledger.index) != list(clock):
            raise ValueError("Account clock differs from Friday fixings")
        # Translate the entire funded balance at today's spot, including the deposit.
        coin = spec.pnl_accounting is vts.PnlAccounting.COIN
        coin_nav = ledger.nav if coin else ledger.nav / spot
        dollars = ledger.nav * spot if coin else ledger.nav
        currency = data.ticker if coin else "USD"
        lots[name] = report.model_event_log.assign(currency=currency)
        wealth[name] = pd.DataFrame(dict(
            spot=spot, coin=coin_nav, usd=dollars, currency=currency,
            realized=ledger.realized, fee=ledger.option_fee,
        ))
        returns[name] = dict(coin=coin_nav.iloc[-1] / coin_nav.iloc[0] - 1,
                             usd=dollars.iloc[-1] / dollars.iloc[0] - 1)
    return Comparison(
        model, pd.concat(lots, names=["sizing", "event"]),
        pd.concat(wealth, names=["sizing", "timestamp"]),
        pd.DataFrame.from_dict(returns, orient="index"), source,
    )


class Locals(Enum):
    ACCOUNT_SIZING = 1


def run_local(local: Locals):
    if local is not Locals.ACCOUNT_SIZING:
        raise ValueError(f"Unknown local case: {local}")
    result = calculate()
    print(result.source)
    print("Friday 08:00 UTC | one weekly straddle | unhedged | mark fills | 0.5% entry premium fee")
    seed = result.wealth.iloc[0]
    print(f"Initial wealth {seed.coin:g} BTC = USD {seed.usd:g}. Both legs target -0.5 of the same pre-entry base.")
    print("Each row shows one of two equal short lots. Exposure is signed USD per leg.")
    openings = result.lots[result.lots.log_type_model == "add"]
    cols = ["timestamp", "allocated_size", "position_units", "exposure_usd"]
    per_leg = openings.loc[openings.trade_id.str.endswith("-P"), cols]
    print(per_leg.to_string(float_format="{:.6f}".format))
    final = result.wealth.groupby(level="sizing").tail(1).droplevel("timestamp")
    print(f"\nFinal wealth at USD {final.spot.iloc[0]:g} per BTC and simple returns in each currency")
    summary = final[["coin", "usd"]].join(result.returns.add_suffix("_return"))
    print(summary.to_string(float_format="{:.6f}".format))


if __name__ == "__main__":
    run_local(local=Locals.ACCOUNT_SIZING)
