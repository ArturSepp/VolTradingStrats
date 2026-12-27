"""Lesson 3. Replay a hand-written model twice, then compare equity hedging policies."""

from enum import Enum
import numpy as np
import pandas as pd
from option_chain_analytics import generate_simulated_options_data

import vol_trading_strats as vts
from vol_trading_strats.backtest.generate_model_portfolio import generate_model_portfolio
from vol_trading_strats.backtest.strategies_config import BenchmarkOptionStrategy
from vol_trading_strats.synthetic import call_panel


def independent_calls():
    """An external producer can send the same decisions without using any SS selector."""
    rows = []
    for lot, symbol, entry, exit_day in [
        ("LC1", "DEMO-20240301-C-106", "2024-01-03", "2024-01-31"),
        ("LC2", "DEMO-20240329-C-106", "2024-01-31", "2024-02-28"),
        ("LC3", "DEMO-20240412-C-104", "2024-02-28", "2024-03-13"),
    ]:
        # A close repeats the original signed allocation and lot ID.
        for day, action in [(entry, "add"), (exit_day, "close")]:
            rows.append((pd.Timestamp(day + " 23:00", tz="UTC"), action, lot, symbol, 1.0))
    return pd.DataFrame(rows, columns=vts.MODEL_PORTFOLIO_COLUMNS)


def replay(data, model, policy, deposit, size, hedge=vts.DeltaHedging.NONE):
    specs = vts.AccountSpecs(
        initial_deposit_usd=deposit,
        trade_level_usd=size,
        portfolio_sizing=vts.PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
        delta_hedging=hedge,
    )
    return vts.backtest_account_portfolio(
        data,
        model_portfolio=model,
        account_specs=specs,
        settlement_policy=policy,
        account_portfolio_event_freq="B",
        hour_offset=23,
        record_account_portfolio_history_log=True,
    )


def call_accounts():
    data, model = call_panel(), independent_calls()
    return {
        size: replay(data, model, vts.OptionSettlementPolicy.US_INDEX_OPTION_MARK, 100_000.0, size)
        for size in (10_000.0, 20_000.0)
    }


def equity_market():
    """Fifteen synthetic business sessions. Use the original OCA prices and Greeks."""
    times = pd.bdate_range("2024-01-01", "2024-01-19", tz="UTC") + pd.Timedelta(hours=23)
    return generate_simulated_options_data(
        ticker="DEMO",
        value_times=times,
        expiries=pd.date_range("2024-01-12 20:00", periods=3, freq="W-FRI", tz="UTC"),
        spot_prices=np.linspace(100.0, 110.0, len(times)),
        contract_size=100.0,
    )


def equity_accounts(data):
    # This separate weekly schedule carries straddles to cash settlement.
    model = generate_model_portfolio(
        data,
        data.get_start_end_date(),
        BenchmarkOptionStrategy.ATM_STRADDLE_SHORT,
        is_apply_open_interest_filter=False,
        portfolio_event_freq="B",
        hour_offset=23,
    )
    return {
        hedge.name: replay(
            data, model, vts.OptionSettlementPolicy.US_EQUITY_CASH, 1_000_000.0, 100_000.0, hedge
        )
        for hedge in (vts.DeltaHedging.NONE, vts.DeltaHedging.DYNAMIC)
    }


class Locals(Enum):
    REPLAY_PORTFOLIO = 1


def run_local(local: Locals):
    if local is not Locals.REPLAY_PORTFOLIO:
        raise ValueError(f'Unknown local case: {local}')
    print("Synthetic index calls | pre-expiry quote closes | USD 100,000 initial NAV")
    calls = call_accounts()
    for size, r in calls.items():
        x = r.account_ledger
        print(
            f"Trade level {size:,.0f}   NAV {x.nav.iloc[-1]:,.2f}   P&L {x.nav.iloc[-1] - x.nav.iloc[0]:,.2f}"
        )
    small, large = (r.account_ledger.nav - 100_000 for r in calls.values())
    np.testing.assert_allclose(large, 2 * small, rtol=0, atol=1e-9)
    print("Identical decisions. Doubling exposure doubles the full P&L path.")

    data = equity_market()
    print(
        f"\nSynthetic equity straddles | intrinsic expiry | {len(data.chain_ts)} quotes, "
        f"{len(data.spot_data)} sessions | USD 1,000,000 initial NAV"
    )
    for name, r in equity_accounts(data).items():
        x = r.account_ledger
        history = r.get_account_portfolio_history_log()
        trades = x.hedge_units.diff().fillna(0).ne(0).sum()
        print(
            f"{name:8s}   NAV {x.nav.iloc[-1]:,.2f}   hedge trades {trades:2d}   "
            f"account history {len(history)} rows"
        )
    print("The final roll leaves two options open. History includes held positions.")


if __name__ == '__main__':
    run_local(local=Locals.REPLAY_PORTFOLIO)
