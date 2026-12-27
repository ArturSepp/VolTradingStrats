"""Lesson 1. Screen overlapping calls and turn three selections into account instructions."""

from enum import Enum
import vol_trading_strats as vts
from vol_trading_strats.synthetic import call_panel


def screen(data):
    """Study 31–60 DTE calls. Both sides must exceed $0.10 per share."""
    return vts.long_calls(
        data,
        max_entry_dte=60,
        exit_dte=30,
        dte_interval=7,
        leg1_delta={"target": 0.30, "min": 0.20, "max": 0.40},
        min_bid_ask=0.10,
    )


class Locals(Enum):
    FIRST_SUCCESS = 1


def run_local(local: Locals):
    if local is not Locals.FIRST_SUCCESS:
        raise ValueError(f'Unknown local case: {local}')
    data = call_panel()
    result = screen(data)
    picks = result.opportunities
    lots = result.portfolio_options
    print("Synthetic OCA index | USD per share | business days at 23:00 UTC")
    print(
        f"{len(picks)} overlapping observations, {len(lots)} selected calls, "
        f"{len(result.model_portfolio)} account instructions"
    )
    print("The first session seeds NAV. When flat, buy the longest eligible expiry.")
    print("Close at the first session with 30 or fewer days left, then allow a new entry.")
    print("\n1  summary | grouped by entry DTE, gross premium returns in decimals")
    print(result.summary.to_string(float_format="{:.5f}".format))
    print("\n2  opportunities | overlapping picks, including unselected observations")
    print(
        picks[["entry_time", "contract", "entry_dte", "delta", "status", "selected"]].to_string(
            index=False, float_format="{:.4f}".format
        )
    )
    print("\n3  portfolio_options | realised outcomes for research")
    print(
        lots[
            ["entry_time", "contract", "entry_mark", "exit_time", "exit_mark", "mark_return"]
        ].to_string(index=False, float_format="{:.5f}".format)
    )
    print("\n4  contracts")
    print(result.contracts)
    print("\n5  model_portfolio | send only these dated decisions to the account")
    print(result.model_portfolio.to_string(index=False))


if __name__ == '__main__':
    run_local(local=Locals.FIRST_SUCCESS)
