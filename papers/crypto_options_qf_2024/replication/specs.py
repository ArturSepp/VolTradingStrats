"""Published labels, signed positions and distinct study windows."""

from dataclasses import dataclass

import pandas as pd

from vol_trading_strats.backtest.execution import Costs, Price
from vol_trading_strats.backtest.funding import Funding


@dataclass(frozen=True)
class Study:
    first: str
    last: str
    costs: Costs
    funding: Funding
    close: bool

    @property
    def clock(self):
        return pd.date_range(self.first, self.last, freq="h", tz="UTC").as_unit("ns")


QUOTED = Costs(Price.MARK, Price.MID, 0.005, 0.0005)
MARKS = Study("2019-04-01", "2024-05-06", QUOTED, Funding.TARGET, False)
WEEKS = Study("2019-05-03 08:00", "2024-05-03 08:00", QUOTED, Funding.TARGET, True)
OOS = Study(
    "2024-11-22 08:00",
    "2026-12-11 08:00",
    Costs(Price.MARK, Price.MARK, 0.005, 0.0005),
    Funding.TARGET,
    True,
)
TENORS = {1: "W", 2: "W", 3: "W", 4: "M", 5: "Q"}
SLOTS = ["ATM C", "25C", "10C", "ATM P", "25P", "10P", "50C", "50P"]
LONG = {
    "Straddle": {"ATM C": 1, "ATM P": 1},
    "25D Strangle": {"25C": 1, "25P": 1},
    "10D Strangle": {"10C": 1, "10P": 1},
    "Call Spread": {"25C": 2, "50C": -1},
    "Put Spread": {"25P": 2, "50P": -1},
    "25D RR": {"25C": 1, "25P": -1},
    "25D ButterFly": {"50C": 1, "50P": 1, "25C": -1, "25P": -1},
}
STRADDLE = {"Short Straddle": {"ATM C": -1, "ATM P": -1}}


def strategies(table):
    if table in (1, 2):
        return {
            f"{side} {delta} {kind}": {slot + kind[0]: sign}
            for kind in ("Call", "Put")
            for side, sign in [("Long", 1), ("Short", -1)]
            for delta, slot in [("ATM", "ATM "), ("25D", "25"), ("10D", "10")]
        }
    return {
        f"{side} {name}".replace("Short Call Spread", "Short Call spread"): {
            slot: sign * weight for slot, weight in legs.items()
        }
        for side, sign in [("Long", 1), ("Short", -1)]
        for name, legs in LONG.items()
    }
