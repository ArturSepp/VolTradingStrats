"""Replay one synthetic path of weekly short inverse straddles in a one-coin account.

Select on Friday at 08:00 UTC, hedge hourly and change only the fee assumptions.
The market, model orders and signed weights are common to every replay.
"""

from enum import Enum

import numpy as np
import pandas as pd
from option_chain_analytics import OptionsDataDFs

import vol_trading_strats as vts
from vol_trading_strats.backtest.inverse import FLOWS, Ledger
from vol_trading_strats.synthetic import inverse_random_panel

IMPLIED_VOL = 0.55
BOOK = "Short Straddle"


def calculate() -> tuple[pd.DataFrame, float, dict[str, Ledger]]:
    """Select once and return orders, annualised sample volatility and coin ledgers.

    The volatility statistic uses every hourly log index return, including the
    week before the first trade. It never enters selection or account sizing.
    """
    data = inverse_random_panel(
        weeks=60,
        implied_vol=IMPLIED_VOL,
        seed=0,
    )
    times = data.chain_ts.exchange_time
    decisions = OptionsDataDFs(
        chain_ts=data.chain_ts.loc[times.dt.day_of_week.eq(4) & times.dt.hour.eq(8)],
        spot_data=data.spot_data.iloc[::168],
        ticker="SIM",
    )
    selected = vts.short_straddles(
        decisions,
        max_entry_dte=7,
        exit_dte=0,
    )
    orders, legs = vts.inverse_orders(decisions, selected.model_portfolio)

    # Deribit standard schedule checked 26 December 2026 (updated 16 December).
    # https://support.deribit.com/hc/en-us/articles/25944746248989-Fees
    # BTC/ETH inverse Friday options cost 3 bp at entry and 1.5 bp on delivery,
    # capped at 12.5% of value. We use midpoint for the entry cap and intrinsic
    # at expiry. Perpetual maker/taker rates are 1.5/3.5 bp. The 5 bp case uses
    # the replication study assumption. These rates do not simulate routing.
    rates = {"Zero explicit fees": 0.0, "1.5 bp": 0.00015, "3.5 bp": 0.00035, "5 bp": 0.00050}
    ledgers = {}
    for label, rate in rates.items():
        costs = vts.Costs(
            fill=vts.Price.MARK,
            fee_base=vts.Price.MID,
            premium_rate=0.0,
            hedge_rate=rate,
            underlying_rate=0.0003 if rate else 0.0,
            delivery_rate=0.00015 if rate else 0.0,
            premium_cap=0.125 if rate else None,
        )
        ledgers[label] = vts.backtest_inverse(
            data,
            orders,
            books={BOOK: legs},
            costs=costs,
            funding=vts.Funding.TARGET,
            usd=False,
            liquidate=True,
        )
    returns = np.diff(np.log(data.spot_data.index_price.to_numpy()))
    realised = float(returns.std(ddof=1) * np.sqrt(8760))
    return orders, realised, ledgers


class Locals(Enum):
    INVERSE_STRADDLES = 1


def run_local(local: Locals) -> None:
    """Display the common decision schedule, signed flows and final coin NAVs."""
    if local is not Locals.INVERSE_STRADDLES:
        raise ValueError(f"Unknown local case {local!r}")
    orders, realised, ledgers = calculate()
    hourly = ledgers["3.5 bp"].hourly
    start, end = hourly.index[0], hourly.index[-1]
    print(f"One synthetic path | seed 0 | {len(orders)} weekly rolls of a short straddle")
    print(f"Index window UTC  {start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M}")
    print(f"First trade UTC   {orders.entry.iloc[0]:%Y-%m-%d %H:%M}")
    print(f"Annual volatility | realised {realised:.4%} | implied {IMPLIED_VOL:.4%}")
    print("Cumulative flows in coin | 3.5 bp")
    for flow in FLOWS:
        print(f"  {flow:18s} {hourly[flow][BOOK].sum():+z.9f}")
    print("Ending NAV in coin | initial NAV 1")
    for label, ledger in ledgers.items():
        print(f"  {label:18s} {ledger.hourly.nav[BOOK].iloc[-1]:.9f}")


if __name__ == '__main__':
    run_local(local=Locals.INVERSE_STRADDLES)
