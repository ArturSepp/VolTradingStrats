"""Lesson 8. Buy the two wings and sell the ATM pair on a weekly inverse market.

The smile quote is known on Friday morning. Settlement and the cost of
trading the combined hedge enter the account only during replay.
"""

from enum import Enum

import numpy as np
import pandas as pd
from option_chain_analytics import OptionsDataDFs

import vol_trading_strats as vts
from vol_trading_strats.backtest.inverse import FLOWS

if __package__:
    from ._risk_premium import controlled_smile, decision_panel, fee_cases, market, replay
else:
    from _risk_premium import controlled_smile, decision_panel, fee_cases, market, replay

BOOK = "Vol butterfly"
FEE = "3.5 bp"
# Each name corresponds to a declared leg, independent of the order of the quote rows.
LEGS = {
    "leg1": ("put", "P", 1),
    "leg2": ("atm_put", "P", -1),
    "leg3": ("atm_call", "C", -1),
    "leg4": ("call", "C", 1),
}


def entry_quotes(panel: OptionsDataDFs, orders: pd.DataFrame, weights: dict) -> pd.DataFrame:
    """Match the four signed legs to observed contracts and measure annual decimal IV."""
    quotes = panel.chain_ts
    times = pd.DatetimeIndex(quotes.exchange_time.unique()).sort_values()
    if not pd.DatetimeIndex(orders.entry).equals(times[1:]) or not orders.expiry.eq(
        orders.entry + pd.Timedelta(weeks=1)
    ).all():
        raise ValueError("Expected one package per week after the seed")
    if weights != {leg: size for leg, (_, _, size) in LEGS.items()}:
        raise ValueError("Expected long wings and a short ATM pair")
    raw = quotes.set_index(["exchange_time", "contract"])
    if not raw.index.is_unique:
        raise ValueError("Duplicate contract at the decision time")
    entry = orders[["entry", "expiry"]].copy()
    entry["premium"] = 0.0
    for leg, (name, right, size) in LEGS.items():
        keys = pd.MultiIndex.from_arrays([orders.entry, orders[leg]], names=raw.index.names)
        q = raw.reindex(keys).reset_index()
        if not (
            q.optiontype.eq(right).all() and q.expiry.equals(orders.expiry)
            and q.source_time.equals(orders.entry) and not q.estimated.any()
            and np.isfinite(q[["pricing_iv", "delta", "mark_price", "strike"]]).all().all()
            and q.pricing_iv.gt(0).all() and q.mark_price.gt(0).all()
        ):
            raise ValueError("Missing or inconsistent entry quote")
        delta = q.delta if right == "C" else -q.delta
        if size > 0 and not delta.between(0.20, 0.30).all():
            raise ValueError("Wing outside the absolute delta band")
        entry[name] = q.contract
        entry[name + "_strike"] = q.strike
        entry[name + "_delta"] = q.delta
        entry[name + "_iv"] = q.pricing_iv
        entry[name + "_mark"] = q.mark_price
        entry[name + "_weight"] = size
        entry["premium"] += size * q.mark_price

    centre = panel.spot_data.index_price.reindex(orders.entry).to_numpy()
    if not (entry.atm_put_strike.eq(entry.atm_call_strike) & entry.atm_put_strike.eq(centre)).all():
        raise ValueError("ATM put and call must share the central strike")
    if not (entry.put_strike.lt(centre) & entry.call_strike.gt(centre)).all():
        raise ValueError("Expected wings on opposite sides of the ATM strike")
    entry["atm_iv"] = (entry.atm_put_iv + entry.atm_call_iv) / 2
    entry["rr"] = entry.call_iv - entry.put_iv
    entry["bf"] = (entry.call_iv + entry.put_iv) / 2 - entry.atm_iv
    return entry


def select(panel: OptionsDataDFs):
    """Select a long strangle and a short straddle together as one package."""
    band = {"min": 0.20, "target": 0.25, "max": 0.30}
    plan = vts.multi_leg(
        panel,
        legs=[
            vts.Leg("P", 1, delta=band),
            vts.Leg("P", -1, atm=True),
            vts.Leg("C", -1, atm=True),
            vts.Leg("C", 1, delta=band),
        ],
        max_entry_dte=7, exit_dte=0,
    )
    orders, weights = vts.inverse_orders(panel, plan.model_portfolio)
    return orders, weights, entry_quotes(panel, orders, weights)


def settlement(spot, put, body, call):
    """Signed coin per package at expiry. The wings limit the payoff in index points before conversion."""
    return (np.maximum(put - spot, 0) + np.maximum(spot - call, 0) - np.abs(spot - body)) / spot


def attribute(data: OptionsDataDFs, accounts: pd.DataFrame, entry: pd.DataFrame) -> pd.DataFrame:
    """Account for the signed debit once and reconcile index settlement with the option flow."""
    rows = accounts.merge(entry, on=["entry", "expiry"], how="left", validate="many_to_one")
    final = data.spot_data.index_price.reindex(rows.expiry).to_numpy()
    rows["intrinsic"] = settlement(final, rows.put_strike, rows.atm_put_strike, rows.call_strike)
    expected = rows.start_nav * (rows.intrinsic - rows.premium)
    if not np.allclose(rows.option, expected, rtol=0, atol=1e-12):
        raise ArithmeticError("Option flow must include one settlement less one signed debit")
    # Ledger turnover is relative to opening NAV. Recover absolute trade size before summing.
    rows["hedge_volume"] = rows.turnover * rows.start_nav
    return rows


def compare(data: OptionsDataDFs, orders: pd.DataFrame, weights: dict, flat: pd.DataFrame) -> pd.DataFrame:
    """Use the flat panel's common contracts for the three independently sized accounts."""
    books = {
        "Short straddle": {"leg2": -1, "leg3": -1},
        "Risk reversal": {"leg1": -1, "leg4": 1},
    }
    reference = vts.backtest_inverse(
        data, orders, books=books, costs=fee_cases()[FEE],
        funding=vts.Funding.TARGET, usd=False, liquidate=True,
    )
    records = []
    for name, book in {**books, BOOK: weights}.items():
        if name == BOOK:
            rows = flat.loc[flat.scenario == FEE]
        else:
            rows = reference.rolls.loc[reference.rolls.series == name]
        if not rows[["entry", "expiry"]].reset_index(drop=True).equals(orders[["entry", "expiry"]]):
            raise ValueError("Comparison requires matched dates")
        records.append(dict(
            strategy=name, entry=rows.entry.iat[0], expiry=rows.expiry.iat[-1], weeks=len(rows),
            scenario=FEE, initial_nav=rows.start_nav.iat[0], terminal_nav=rows.end_nav.iat[-1],
            net_return=rows.end_nav.iat[-1] / rows.start_nav.iat[0] - 1,
            **{side: book.get(leg, 0) for leg, (side, _, _) in LEGS.items()},
        ))
    return pd.DataFrame(records).set_index("strategy")


def calculate() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return unrounded weekly flows, scenario totals and the flat-smile comparison."""
    base = market()
    results = []
    reference = None
    for smile, curvature in (("Flat", 0.0), ("Rich wings", 0.02)):
        data = controlled_smile(base, tilt=0.0, curvature=curvature)
        orders, weights, entry = select(decision_panel(data))
        ratios = entry[["put_strike", "call_strike"]].div(entry.atm_put_strike, axis=0)
        if not np.allclose(ratios, [0.95, 1.05], rtol=0, atol=1e-12):
            raise ValueError("Expected the two outer strikes on this grid")
        if reference is not None and not orders.equals(reference):
            raise ValueError("Curvature changed the traded contracts")
        rows = attribute(data, replay(data, orders, weights, BOOK), entry)
        if reference is None:
            reference = orders
            comparison = compare(data, orders, weights, rows)
        results.append(rows.assign(smile=smile))
    rolls = pd.concat(results, ignore_index=True)
    by_case = rolls.groupby(["smile", "scenario"], sort=False)
    totals = by_case[list(FLOWS) + ["hedge_volume"]].sum()
    totals["weeks"] = by_case.size()
    totals["terminal_nav"] = by_case.end_nav.last()
    totals["net_return"] = totals.terminal_nav - 1
    return rolls, totals, comparison


class Locals(Enum):
    CONVEXITY = 1


def run_local(local: Locals) -> None:
    if local is not Locals.CONVEXITY:
        raise ValueError(f"Unknown local case {local!r}")
    rolls, totals, comparison = calculate()
    first = rolls.iloc[0]
    print("Inverse volatility butterfly | buy both wings, sell both ATM options")
    print(f"{first.entry:%Y-%m-%d %H:%M} to {first.expiry:%Y-%m-%d %H:%M} UTC | strikes in index points")
    print(f"Put {first.put_strike:.5f} | ATM {first.atm_put_strike:.5f} | call {first.call_strike:.5f}")
    print("Target absolute delta 0.25 | annual IV | BF and RR in volatility points")
    print("Signed premium in coin per pair of wings less the ATM pair. Negative means a credit.")
    print("Smile       Put delta / IV    ATM IV   Call delta / IV   BF pts   RR pts    Premium")
    for row in rolls.drop_duplicates("smile").itertuples():
        print(f"{row.smile:11} {row.put_delta:+.4f} / {row.put_iv:.1%}   {row.atm_iv:.1%}    "
              f"{row.call_delta:+.4f} / {row.call_iv:.1%}  {100 * row.bf:+7.3f} "
              f"{100 * row.rr:+7.3f} {row.premium:+.7f}")

    print("\nSigned coin totals from one coin | hourly hedge | fees in coin | turnover in hedge units")
    print("Smile       Perp fee     Option     Perp     Exec     Fund   Opt fee   Hedge fee  Turnover      Net")
    for (smile, fee), row in totals.iterrows():
        label = "Zero fees" if fee == "Zero explicit fees" else fee
        print(f"{smile:11} {label:9} {row.option:+8.4f} {row.perp:+8.4f} {row.execution:+8.4f} "
              f"{row.funding:+8.4f} {row.option_fee:+9.4f} {row.hedge_fee:+10.4f} "
              f"{row.hedge_volume:9.2f} {row.net_return:9.3%}")
    print("Option fills at mark. Zero explicit fees retains funding and execution.")

    case = comparison.iloc[0]
    print(f"\nFlat IV | {case.entry:%Y-%m-%d} to {case.expiry:%Y-%m-%d} at 08:00 UTC | "
          f"{case.weeks} weeks | one initial coin | {FEE} perpetual fee")
    print("Signed contracts per opening coin, one underlying unit each")
    print("Strategy         Put wing   ATM put  ATM call  Call wing     Net coin return")
    for name, row in comparison.iterrows():
        print(f"{name:16} {row.put:8g} {row.atm_put:9g} {row.atm_call:9g} {row.call:10g} "
              f"{row.net_return:18.3%}")
    print("Equal leg counts do not guarantee vega neutrality. Risk budgets differ across these trades.")


if __name__ == "__main__":
    run_local(local=Locals.CONVEXITY)
