"""Lessons 4–6. Separate execution, explicit charges and funding on 60 synthetic weeks."""

from enum import Enum
import pandas as pd

import vol_trading_strats as vts
from vol_trading_strats.synthetic import inverse_panel


def run_book(data, orders, fill, *, usd=False, funding=vts.Funding.TARGET):
    # One short call and one short put per unit of opening capital.
    return vts.backtest_inverse(
        data,
        orders,
        {"Short Straddle": {"ATM C": -1, "ATM P": -1}},
        vts.Costs(fill=fill, fee_base=vts.Price.MID, premium_rate=0.005, hedge_rate=0.0005),
        funding,
        usd=usd,
        liquidate=True,
    )


def compare(data, orders):
    fills = {
        rule: run_book(data, orders, rule) for rule in (vts.Price.MARK, vts.Price.MID, vts.Price.SIDE)
    }
    # Isolate one change at a time against the same coin/target/mark baseline.
    accounts = {
        "coin / target": fills[vts.Price.MARK],
        "coin / prior": run_book(data, orders, vts.Price.MARK, funding=vts.Funding.PRIOR),
        "USD / target": run_book(data, orders, vts.Price.MARK, usd=True),
    }
    return fills, accounts


def first_costs(fills):
    """Report positive costs in bp of starting NAV, before later sizing diverges."""
    rows = {}
    for rule, book in fills.items():
        first = book.hourly.xs("Short Straddle", level=1, axis=1).iloc[0]
        rows[rule.name] = {
            "shortfall": -first.entry_vs_mark,
            "option fee": -first.option_fee,
            "hedge fee": -first.hedge_fee,
            "three costs": -(first.entry_vs_mark + first.option_fee + first.hedge_fee),
            "hedge execution P&L": first.execution,
        }
    return pd.DataFrame.from_dict(rows, orient="index") * 10_000


class Locals(Enum):
    EXECUTION_SENSITIVITY = 1


def run_local(local: Locals):
    if local is not Locals.EXECUTION_SENSITIVITY:
        raise ValueError(f'Unknown local case: {local}')
    data, orders = inverse_panel()
    fills, accounts = compare(data, orders)
    print(
        f"Synthetic inverse straddles | {len(orders)} weekly rolls, {len(data.spot_data):,} hours"
    )
    print("First entry in bp of opening NAV | 0.5% of midpoint premium and 5 bp of hedge turnover")
    print(first_costs(fills).to_string(float_format=lambda x: f"{x:.2f}" if x else "0.00"))
    print("The last column is signed and excluded from the three costs.")
    print("\nMark fills | one unit of initial NAV in each account's own currency")
    print("Account           first call units    cumulative funding       end NAV")
    for name, book in accounts.items():
        x = book.hourly.xs("Short Straddle", level=1, axis=1)
        units = book.positions.iloc[0].quantity
        print(f"{name:16s}  {units:16.6f}   {x.funding.sum():19.8f}   {x.nav.iloc[-1]:11.6f}")
    print("USD size divides opening NAV by the index. Coin size uses opening NAV directly.")
    print(
        "Prior funding uses the held hedge. Target funding uses the ending target, flat at expiry."
    )
    print("Index intrinsic settles each pair. The synthetic path illustrates accounting only.")


if __name__ == '__main__':
    run_local(local=Locals.EXECUTION_SENSITIVITY)
