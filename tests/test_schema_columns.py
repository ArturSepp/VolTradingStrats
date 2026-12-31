"""Replay the documented selection, USD account and inverse market columns offline."""

from pathlib import Path
import re

import pandas as pd
from option_chain_analytics import OptionsDataDFs

import vol_trading_strats as vts
from vol_trading_strats.synthetic import call_panel, inverse_random_panel


def _select(data: OptionsDataDFs) -> pd.DataFrame:
    return vts.long_calls(
        data,
        max_entry_dte=60,
        exit_dte=30,
        dte_interval=7,
        leg1_delta={"min": 0.20, "target": 0.30, "max": 0.40},
        min_bid_ask=0.10,
    ).model_portfolio


def _account(data: OptionsDataDFs, model: pd.DataFrame) -> float:
    account = vts.backtest_account_portfolio(
        data,
        model_portfolio=model,
        account_specs=vts.AccountSpecs(
            initial_deposit_usd=100_000.0,
            trade_level_usd=10_000.0,
            portfolio_sizing=vts.PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
            delta_hedging=vts.DeltaHedging.NONE,
        ),
        settlement_policy=vts.OptionSettlementPolicy.US_INDEX_OPTION_MARK,
        account_portfolio_event_freq="B",
        hour_offset=23,
    )
    account.check_accounting()
    return account.account_ledger.nav.iloc[-1]


def _orders(market: OptionsDataDFs) -> tuple[pd.DataFrame, dict[str, float]]:
    clock = market.spot_data.index[::168]
    weekly = OptionsDataDFs(
        chain_ts=market.chain_ts.loc[market.chain_ts.exchange_time.isin(clock)],
        spot_data=market.spot_data.loc[clock],
        ticker="SIM",
    )
    model = vts.short_straddles(weekly, max_entry_dte=7, exit_dte=0).model_portfolio
    return vts.inverse_orders(weekly, model)


def _hourly(market: OptionsDataDFs, orders: pd.DataFrame, weights: dict[str, float]) -> pd.DataFrame:
    ledger = vts.backtest_inverse(
        market,
        orders,
        books={"Short Straddle": weights},
        costs=vts.Costs(
            fill=vts.Price.MARK,
            fee_base=vts.Price.MID,
            premium_rate=0.0,
            hedge_rate=0.00035,
            underlying_rate=0.0003,
            delivery_rate=0.00015,
            premium_cap=0.125,
        ),
        funding=vts.Funding.TARGET,
        usd=False,
        liquidate=True,
    )
    ledger.check()
    return ledger.hourly


def _panel(data: OptionsDataDFs, heading: str) -> OptionsDataDFs:
    """Select only the chain and spot columns named in the requested schema table."""
    schema = (Path(__file__).resolve().parents[1] / "docs/schema.rst").read_text(encoding="utf-8")
    section = schema.split(f"\n{heading}\n", 1)[1]
    table = section.split(".. list-table::", 1)[1].split("\n\n", 1)[1].split("\n\n", 1)[0]
    rows = re.findall(r"^   \* - ``(chain_ts|spot_data)\.(\w+)``$", table, re.M)
    assert rows and len(set(rows)) == len(rows)
    return OptionsDataDFs(
        chain_ts=data.chain_ts[[col for frame, col in rows if frame == "chain_ts"]].copy(),
        spot_data=data.spot_data[[col for frame, col in rows if frame == "spot_data"]].copy(),
        ticker=data.ticker,
    )


def test_selection_columns_are_sufficient() -> None:
    data = call_panel()
    actual = _select(_panel(data, "Selection"))
    pd.testing.assert_frame_equal(actual, _select(data), check_exact=True)


def test_account_columns_are_sufficient() -> None:
    data = call_panel()
    nav = _account(_panel(data, "General account replay"), _select(data))
    assert round(nav, 2) == 99_862.25


def test_inverse_columns_are_sufficient() -> None:
    data = inverse_random_panel(weeks=3, implied_vol=0.55, seed=0)
    orders, weights = _orders(data)
    assert len(orders) == 2
    actual = _hourly(_panel(data, "Inverse ledger"), orders, weights)
    pd.testing.assert_frame_equal(actual, _hourly(data, orders, weights), check_exact=True)
