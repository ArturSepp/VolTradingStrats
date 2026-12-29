"""Common market, clock and coin accounting for the inverse risk premium lessons."""

import numpy as np
import pandas as pd
from option_chain_analytics import OptionsDataDFs

import vol_trading_strats as vts
from vol_trading_strats.backtest.inverse import FLOWS
from vol_trading_strats.synthetic import inverse_random_panel

HOURS = 7 * 24
WEEKS = 60
IV = 0.55


def market() -> OptionsDataDFs:
    """Attach the simulation's pricing input to the quotes it produced."""
    data = inverse_random_panel(weeks=WEEKS, implied_vol=IV, seed=0)
    data.chain_ts["pricing_iv"] = IV
    return data


def decision_panel(data: OptionsDataDFs) -> OptionsDataDFs:
    """Keep only Friday 08:00 UTC snapshots, including the initial seed."""
    clock = pd.date_range("2024-01-05 08:00", periods=WEEKS * HOURS + 1, freq="h", tz="UTC")
    if not data.spot_data.index.equals(clock):
        raise ValueError("Expected the complete hourly UTC clock")
    listings = clock[:-1:HOURS]
    q = data.chain_ts.loc[data.chain_ts.exchange_time.isin(listings)].copy()
    if q.duplicated(["exchange_time", "contract"]).any():
        raise ValueError("Duplicate entry quote")
    if not q.source_time.eq(q.exchange_time).all() or q.estimated.any():
        raise ValueError("Expected fresh entry quotes")
    if not q.expiry.eq(q.exchange_time + pd.Timedelta(weeks=1)).all():
        raise ValueError("Expected a single weekly expiry at each listing")
    # Both rights must be present at every strike. An incomplete pair could
    # otherwise make the selector silently move to a neighbouring strike.
    counts = q.groupby(["exchange_time", "strike", "optiontype"]).size().unstack()
    if (
        set(counts) != {"P", "C"}
        or not counts.eq(1).all().all()
        or not counts.groupby(level=0).size().reindex(listings).eq(5).all()
    ):
        raise ValueError("Expected five complete strike pairs per listing")
    return OptionsDataDFs(chain_ts=q, spot_data=data.spot_data.loc[clock[::HOURS]], ticker="SIM")


def realised_vol(index_price: pd.Series, orders: pd.DataFrame) -> np.ndarray:
    """Annualised sample volatility on (entry, expiry], one value per traded week."""
    clock = index_price.index
    if len(clock) != WEEKS * HOURS + 1 or not clock.equals(
        pd.date_range(clock[0], periods=len(clock), freq="h")
    ):
        raise ValueError("Expected continuous hourly index observations")
    if not (
        pd.DatetimeIndex(orders.entry).equals(clock[HOURS:-1:HOURS])
        and pd.DatetimeIndex(orders.expiry).equals(clock[2 * HOURS::HOURS])
    ):
        raise ValueError("Expected every weekly entry and expiry after the seed")
    spot = index_price.to_numpy(dtype=float)
    if not (np.isfinite(spot) & (spot > 0)).all():
        raise ValueError("Expected finite positive index levels")
    # Difference before reshaping. A shared settlement is the next opening
    # level and each of the 168 hourly returns belongs to just one roll.
    changes = np.log(spot[1:] / spot[:-1])
    return changes[HOURS:].reshape(-1, HOURS).std(axis=1, ddof=1) * np.sqrt(8760)


def fee_cases() -> dict[str, vts.Costs]:
    """Lesson 5 assumptions. Only the perpetual rate varies across paid cases."""
    rates = {"Zero explicit fees": 0.0, "1.5 bp": 0.00015, "3.5 bp": 0.00035, "5 bp": 0.00050}
    return {
        label: vts.Costs(
            fill=vts.Price.MARK,
            fee_base=vts.Price.MID,
            premium_rate=0.0,
            hedge_rate=rate,
            underlying_rate=0.0003 if rate else 0.0,
            delivery_rate=0.00015 if rate else 0.0,
            premium_cap=0.125 if rate else None,
        )
        for label, rate in rates.items()
    }


def replay(data: OptionsDataDFs, orders: pd.DataFrame, legs: dict[str, float], book: str) -> pd.DataFrame:
    """Reuse fixed tickets. Each account sizes its signed legs at its own opening NAV."""
    cases = []
    for label, costs in fee_cases().items():
        ledger = vts.backtest_inverse(
            data, orders, books={book: legs}, costs=costs,
            funding=vts.Funding.TARGET, usd=False, liquidate=True,
        )
        rolls = ledger.rolls.copy()
        if not rolls[["entry", "expiry"]].equals(orders[["entry", "expiry"]]):
            raise ValueError("Ledger does not cover the decision schedule")
        rolls["net_coin"] = rolls[list(FLOWS)].sum(axis=1)
        rolls["return_coin"] = rolls.end_nav / rolls.start_nav - 1
        if not np.allclose(rolls.net_coin, rolls.end_nav - rolls.start_nav, rtol=0, atol=1e-12):
            raise ArithmeticError("Signed roll flows do not reconcile")
        if not np.isclose(
            (1 + rolls.return_coin).prod(), ledger.hourly.nav[book].iloc[-1], rtol=0, atol=1e-12
        ):
            raise ArithmeticError("Compounded roll returns do not reconcile")
        cases.append(rolls.assign(scenario=label))
    return pd.concat(cases, ignore_index=True)
