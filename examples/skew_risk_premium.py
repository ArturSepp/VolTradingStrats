"""Lesson 7. Compare a quoted risk reversal with the return on a hedged trade.

The OCA history illustrates rolling maturities. A separate inverse market
holds the index path fixed while the call and put wings change price.
"""

from enum import Enum

import numpy as np
import option_chain_analytics as oca
import pandas as pd

import vol_trading_strats as vts

if __package__:
    from ._risk_premium import controlled_smile, decision_panel, market, replay
else:
    from _risk_premium import controlled_smile, decision_panel, market, replay

TILTS = {"Flat": 0.0, "Call rich": 0.02, "Put rich": -0.02}


def rolled_quotes(chains: dict, days: int) -> pd.DataFrame:
    """Recover the actual nearest wings behind OCA's decimal log-strike slope."""
    if any(chains[t].value_time != t for t in chains):
        raise ValueError("Expected snapshots at the scheduled observation times")
    result = oca.compute_atm_vol_skew_timeseries(
        chains=chains, days_before_roll=days, delta=0.25
    )
    # Keep the observation on the schedule even when no expiry qualifies.
    schedule = pd.DatetimeIndex(sorted(chains), name="value_time")
    result = result.reindex(schedule)
    result["minimum_days"] = days
    result["observation_time"] = [chains[t].value_time for t in schedule]
    wings = []
    for t, expiry_id in result.expiry_id.items():
        row = {}
        if pd.notna(expiry_id):
            chain = chains[t]
            for side, delta, selector in (
                ("call", 0.25, chain.get_call_delta_option_id),
                ("put", -0.25, chain.get_put_delta_option_id),
            ):
                contract = selector(
                    slice_id=expiry_id, delta=delta,
                    nearest_strike_on_grid=oca.NearestStrikeOnGrid.NEAREST,
                )
                if contract is not None:
                    quote = chain.get_contract_data(contract=contract)
                    row[side] = contract
                    row[f"{side}_strike"] = quote[oca.SliceColumn.STRIKE]
                    row[f"{side}_iv"] = quote[oca.SliceColumn.MARK_IV]
                    row[f"{side}_delta"] = quote[oca.SliceColumn.DELTA]
        wings.append(row)
    for side in ("put", "call"):
        for suffix in ("", "_strike", "_iv", "_delta"):
            key = side + suffix
            result[key] = [row.get(key, np.nan) for row in wings]
    result["rr"] = result.call_iv - result.put_iv
    return result.rename(columns={"skew": "slope"})


def chain_study() -> pd.DataFrame:
    """Measure two minimum tenors on OCA's own synthetic history."""
    data = oca.generate_simulated_options_history()
    chains = oca.create_chain_timeseries(
        options_data=data, dates_schedule=data.get_timeindex(), time_selection="exact"
    )
    return pd.concat([rolled_quotes(chains, days) for days in (7, 14)]).reset_index()


def select(decisions: oca.OptionsDataDFs, direction: str):
    """Choose one signed weekly pair and measure its smile at entry only."""
    selected = vts.risk_reversals(decisions, direction=direction, max_entry_dte=7, exit_dte=0)
    orders, legs = vts.inverse_orders(decisions, selected.model_portfolio)
    quotes = decisions.chain_ts
    times = pd.DatetimeIndex(quotes.exchange_time.unique()).sort_values()
    if not pd.DatetimeIndex(orders.entry).equals(times[1:]):
        raise ValueError("Missing an eligible risk reversal")
    raw = quotes.set_index(["exchange_time", "contract"])
    entry = orders[["entry", "expiry"]].copy()
    for leg in legs:
        keys = pd.MultiIndex.from_arrays([orders.entry, orders[leg]])
        q = raw.loc[keys].reset_index()
        if (
            not q.source_time.equals(orders.entry) or not q.expiry.equals(orders.expiry)
            or q.optiontype.nunique() != 1 or not q.delta.abs().between(0.20, 0.30).all()
        ):
            raise ValueError("Inconsistent wing quote")
        side = {"P": "put", "C": "call"}[q.optiontype.iat[0]]
        entry[side] = q.contract
        entry[f"{side}_strike"] = q.strike
        entry[f"{side}_delta"] = q.delta
        entry[f"{side}_iv"] = q.pricing_iv
        entry[f"{side}_mark"] = q.mark_price
        entry[f"{side}_weight"] = legs[leg]

    # The central strike was fixed at issue. Use the actual pair at that strike.
    centre = decisions.spot_data.index_price.reindex(orders.entry).to_numpy()
    body = quotes.loc[quotes.strike.eq(quotes.exchange_time.map(decisions.spot_data.index_price))]
    atm = body.pivot(index="exchange_time", columns="optiontype", values="pricing_iv")
    pair = atm.reindex(index=orders.entry, columns=["C", "P"]).to_numpy()
    if not np.isfinite(pair).all() or not (
        (entry.put_strike < centre) & (centre < entry.call_strike)
    ).all():
        raise ValueError("Require both ATM quotes between the two wings")
    entry["atm_strike"] = centre
    entry["atm_iv"] = pair.mean(axis=1)
    entry["call_minus_atm"] = entry.call_iv - entry.atm_iv
    entry["put_minus_atm"] = entry.put_iv - entry.atm_iv
    entry["rr"] = entry.call_iv - entry.put_iv
    entry["slope"] = entry.rr / np.log(entry.call_strike / entry.put_strike)
    # Positive is a debit per package. This quote is not another ledger charge.
    entry["premium"] = entry.call_mark * entry.call_weight + entry.put_mark * entry.put_weight
    return orders, legs, entry


def trade_study() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reselect on each tilted panel and keep the comparison conditional on matched IDs."""
    base = market()
    reference = None
    results = []
    for name, tilt in TILTS.items():
        data = controlled_smile(base, tilt)
        decisions = decision_panel(data)
        for direction in ("long", "short"):
            orders, legs, entry = select(decisions, direction)
            ratios = entry[["put_strike", "call_strike"]].div(entry.atm_strike, axis=0)
            if not np.allclose(ratios, [0.95, 1.05], rtol=0, atol=1e-12):
                raise ValueError("Expected the two outer strikes on this grid")
            if reference is None:
                reference = orders
            if not orders.equals(reference):
                raise ValueError("Tilt or orientation changed the tickets")
            accounts = replay(data, orders, legs, "Risk reversal")
            rolls = accounts.merge(entry, on=["entry", "expiry"], validate="many_to_one", how="left")
            results.append(rolls.assign(smile=name, direction=direction))
    rows = pd.concat(results, ignore_index=True)
    by_case = rows.groupby(["smile", "direction", "scenario"], sort=False)
    totals = by_case.agg(weeks=("entry", "size"), terminal_nav=("end_nav", "last"))
    totals["net_return"] = totals.terminal_nav - 1.0
    return rows, totals


def calculate() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return separate OCA observations, weekly trades and compounded results."""
    return chain_study(), *trade_study()


class Locals(Enum):
    SKEW = 1


def run_local(local: Locals) -> None:
    if local is not Locals.SKEW:
        raise ValueError(f"Unknown local case {local!r}")
    history, rolls, totals = calculate()
    print("OCA synthetic history | nearest 0.25 absolute delta | UTC")
    print("RR in volatility points = 100 x (call IV - put IV). Slope in decimal IV per log-strike.")
    for _, row in history.groupby("minimum_days").head(1).iterrows():
        print(f"{row.observation_time:%Y-%m-%d %H:%M} | minimum {row.minimum_days}d | "
              f"expiry {row.expiry:%Y-%m-%d %H:%M} ({row.dte:g}d) | "
              f"RR {100 * row.rr:+.3f} | slope {row.slope:+.4f}")

    long = rolls.loc[rolls.direction == "long"].drop_duplicates("smile")
    first = long.iloc[0]
    print("\nSeparate inverse simulation | VTS requires both absolute deltas in [0.20, 0.30].")
    print(f"{first.entry:%Y-%m-%d %H:%M} to {first.expiry:%Y-%m-%d %H:%M} UTC | "
          f"ATM {first.atm_strike:.5f} at {first.atm_iv:.1%} IV")
    print(f"Strikes in index points | call {first.call_strike:.5f} | put {first.put_strike:.5f}")
    print("Long call, short put | annual IV | positive premium is coin paid per pair")
    print("Smile       Call delta / IV    Put delta / IV     RR pts    Slope    Premium")
    for row in long.itertuples():
        print(f"{row.smile:10}  {row.call_delta:+.4f} / {row.call_iv:.1%}    "
              f"{row.put_delta:+.4f} / {row.put_iv:.1%}   "
              f"{100 * row.rr:+7.3f}  {row.slope:+7.4f}  {row.premium:+.7f}")

    print("Call and put IV minus ATM, in volatility points")
    for row in long.itertuples():
        print(f"{row.smile:10}  {100 * row.call_minus_atm:+.3f}  {100 * row.put_minus_atm:+.3f}")

    print(f"\nNet coin returns | {totals.weeks.iloc[0]} weeks | hourly hedges | reverse sells the call and buys the put")
    print("Smile       Direction    Zero fees      1.5 bp      3.5 bp        5 bp")
    for (smile, direction), group in totals.groupby(level=["smile", "direction"], sort=False):
        label = "Call - put" if direction == "long" else "Reverse"
        print(f"{smile:10}  {label:10}" + "".join(f"{r:12.3%}" for r in group.net_return))
    print("Zero explicit fees retains funding and execution. Both directions pay costs in the paid cases.")
    print("RR describes entry prices. Hedged returns depend on the path and cannot establish a premium.")


if __name__ == "__main__":
    run_local(local=Locals.SKEW)
