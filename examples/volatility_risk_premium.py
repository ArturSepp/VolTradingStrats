"""Lesson 6. Compare an ATM volatility spread with a hedged short straddle.

Friday 08:00 UTC quotes determine the two tickets. Subsequent hourly returns
enter the report only. Volatilities are annual decimals and NAV is in coin.
"""

from enum import Enum

import numpy as np
import pandas as pd
from option_chain_analytics import OptionsDataDFs

import vol_trading_strats as vts
from vol_trading_strats.backtest.inverse import FLOWS

if __package__:
    from ._risk_premium import decision_panel, market, realised_vol, replay
else:
    from _risk_premium import decision_panel, market, realised_vol, replay


def select(data: OptionsDataDFs) -> tuple[pd.DataFrame, dict[str, float], pd.DataFrame]:
    """Join both ATM tickets to their original quotes by time and contract."""
    decisions = decision_panel(data)
    selected = vts.short_straddles(decisions, max_entry_dte=7, exit_dte=0)
    orders, legs = vts.inverse_orders(decisions, selected.model_portfolio)
    quotes = decisions.chain_ts.set_index(["exchange_time", "contract"])
    entry = orders[["entry", "expiry"]].copy()
    for leg in legs:
        keys = pd.MultiIndex.from_arrays([orders.entry, orders[leg]])
        q = quotes.loc[keys].reset_index()
        if not q.expiry.equals(orders.expiry) or q.optiontype.nunique() != 1:
            raise ValueError("Inconsistent right or expiry across the selected tickets")
        side = {"P": "put", "C": "call"}[q.optiontype.iat[0]]
        if side in entry or legs[leg] != -1.0:
            raise ValueError("Expected one short put and one short call")
        entry[side] = q.contract
        entry[f"{side}_strike"] = q.strike
        entry[f"{side}_delta"] = q.delta
        entry[f"{side}_iv"] = q.pricing_iv
    if not entry.put_strike.equals(entry.call_strike):
        raise ValueError("ATM tickets must share a strike")
    iv = entry[["put_iv", "call_iv"]].to_numpy()
    if not (np.isfinite(iv) & (iv > 0)).all():
        raise ValueError("Expected two finite positive entry IVs")
    entry["strike"] = entry.pop("put_strike")
    entry = entry.drop(columns="call_strike")
    entry["entry_iv"] = iv.mean(axis=1)
    return orders, legs, entry


def summarise(rolls: pd.DataFrame) -> pd.DataFrame:
    """Count positive spreads and strict coin losses before rounding."""
    positive = rolls.entry_iv > rolls.realised_vol
    loss = rolls.end_nav < rolls.start_nav
    return (
        rolls.assign(positive=positive, lost=positive & loss)
        .groupby("scenario", sort=False)
        .agg(weeks=("entry", "size"), positive=("positive", "sum"),
             losses=("lost", "sum"), terminal_nav=("end_nav", "last"))
    )


def calculate() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return all unrounded weekly observations and totals by fee scenario."""
    data = market()
    orders, legs, entry = select(data)
    accounts = replay(data, orders, legs, "Short Straddle")
    entry["realised_vol"] = realised_vol(data.spot_data.index_price, orders)
    entry["spread"] = entry.entry_iv - entry.realised_vol
    rolls = accounts.merge(entry, on=["entry", "expiry"], validate="many_to_one", how="left")
    return rolls, summarise(rolls)


class Locals(Enum):
    VOLATILITY_SPREAD = 1


def run_local(local: Locals) -> None:
    """Show why a positive volatility spread can coincide with a trading loss."""
    if local is not Locals.VOLATILITY_SPREAD:
        raise ValueError(f"Unknown local case {local!r}")
    rolls, totals = calculate()
    print("Synthetic short straddle | weekly Friday 08:00 UTC | hourly perpetual hedge")
    print("Positive means entry IV exceeded subsequent realised volatility.")
    print("Perpetual fee       Weeks  Positive  Of those, losses  End NAV (coin)")
    for case, row in totals.iterrows():
        print(f"{case:19} {row.weeks:5.0f} {row.positive:9.0f} {row.losses:17.0f} {row.terminal_nav:15.9f}")

    # Fix the example week in the report only. It never enters selection.
    week = pd.Timestamp("2024-05-03 08:00", tz="UTC")
    trade = rolls.loc[(rolls.entry == week) & (rolls.scenario == "3.5 bp")].squeeze()
    print(f"\n{trade.entry:%Y-%m-%d %H:%M} to {trade.expiry:%Y-%m-%d %H:%M} UTC | 3.5 bp")
    print(f"Short one put and one call per opening coin | ATM strike {trade.strike:.6f} index points")
    print(f"Annual IV {trade.entry_iv:.3%} | realised {trade.realised_vol:.3%} | "
          f"spread {100 * trade.spread:+.3f} volatility points")
    print("Signed flows in coin")
    for flow in FLOWS:
        print(f"  {flow:16s} {trade[flow]:+.9f}")
    print(f"NAV {trade.start_nav:.9f} {trade.net_coin:+.9f} = {trade.end_nav:.9f} coin"
          f" | return {trade.return_coin:+.4%}")
    print("The hourly hedge lost more than the options earned. Each move met a different hedge size.")
    print("Hedge trades execute at the last price. Positive funding debits a long hedge.")
    print("Execution, fees and funding also affect the return. One path cannot estimate an expected premium.")


if __name__ == "__main__":
    run_local(local=Locals.VOLATILITY_SPREAD)
