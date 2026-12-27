"""Independent clock, price and sampling checks for the seeded inverse market."""

import math
import statistics

import numpy as np
import pandas as pd
import pytest
from option_chain_analytics import OptionsDataDFs

from vol_trading_strats.synthetic import inverse_panel, inverse_random_panel


@pytest.fixture(scope="module")
def market() -> OptionsDataDFs:
    return inverse_random_panel()


@pytest.mark.parametrize("target", [0.55, 0.30])
def test_realised_volatility(market: OptionsDataDFs, target: float) -> None:
    data = market if target == 0.55 else inverse_random_panel(realised_vol=target)
    index = data.spot_data.index_price
    returns = (math.log(b / a) for a, b in zip(index, index.iloc[1:]))
    observed = statistics.stdev(returns) * math.sqrt(8760)
    assert abs(observed - target) < 0.02, (observed, target)


def test_seed_zero_clock_and_path(market: OptionsDataDFs) -> None:
    prices = market.spot_data
    clock = pd.date_range(
        "2024-01-05 08:00",
        periods=10081,
        freq="h",
        tz="UTC",
    )
    assert prices.index.equals(clock)
    # Seed 0 on the locked NumPy 2.5.5 build. Use tolerances across builds.
    checkpoints = {
        0: 100.0,
        1: 100.07218342724533,
        24: 98.36238613250924,
        167: 102.26610026505996,
        168: 101.37457861171382,
        336: 91.53784763608311,
        5040: 83.44470851901983,
        9912: 123.59626114202626,
        10080: 114.5696177060898,
    }
    np.testing.assert_allclose(
        prices.index_price.iloc[list(checkpoints)],
        list(checkpoints.values()),
        rtol=1e-10,
        atol=1e-12,
    )
    shocks = np.random.Generator(np.random.PCG64(0)).standard_normal(10080)
    expected = 0.55 * shocks / math.sqrt(8760) - 0.55**2 / 17520
    returns = np.log(prices.index_price / prices.index_price.shift()).iloc[1:]
    np.testing.assert_allclose(returns, expected, rtol=0, atol=1e-14)
    np.testing.assert_array_equal(prices.last_price, prices.index_price)
    np.testing.assert_array_equal(prices.mark_price, prices.index_price * 1.0001)
    np.testing.assert_array_equal(prices.fund, 1e-5 * np.cos(np.arange(len(clock)) / 72))
    assert not prices.funding_proxy.any()


def test_fixed_strikes_and_every_pair(market: OptionsDataDFs) -> None:
    original, _ = inverse_panel()
    quotes = market.chain_ts
    spot = market.spot_data.index_price
    assert quotes.columns.equals(original.chain_ts.columns)
    assert market.spot_data.columns.equals(original.spot_data.columns)
    assert len(quotes) == 100800 and quotes.contract.nunique() == 600
    assert quotes.exchange_time.equals(quotes.source_time)
    assert not quotes.estimated.any()
    assert not quotes.duplicated(["exchange_time", "contract"]).any()
    contracts = quotes.groupby("contract")
    assert contracts.size().eq(168).all()
    assert contracts[["expiry", "strike", "optiontype"]].nunique().eq(1).all().all()
    assert quotes.expiry.drop_duplicates().tolist() == spot.index[168::168].tolist()
    for expiry, week in quotes.groupby("expiry"):
        start = expiry - pd.Timedelta(days=7)
        times = week.exchange_time.drop_duplicates().sort_values()
        assert times.tolist() == spot.loc[start:expiry].index[:-1].tolist()
        assert week.groupby("exchange_time").size().eq(10).all()
        strikes = spot.at[start] * np.array([0.95, 0.975, 1.0, 1.025, 1.05])
        np.testing.assert_array_equal(np.sort(week.strike.unique()), strikes)
    np.testing.assert_array_equal(quotes.bid_price, quotes.mark_price * 0.96)
    np.testing.assert_array_equal(quotes.ask_price, quotes.mark_price * 1.02)
    np.testing.assert_array_equal(quotes.underlying_price, quotes.exchange_time.map(spot) * 1.001)
    pairs = quotes.pivot(
        index=["exchange_time", "expiry", "strike"],
        columns="optiontype",
        values="mark_price",
    )
    assert pairs.shape == (50400, 2) and pairs.notna().all().all()
    forward = pairs.index.get_level_values("exchange_time").map(spot) * 1.001
    strike = pairs.index.get_level_values("strike")
    assert (pairs.C - pairs.P - (1 - strike / forward)).abs().max() < 1e-12


def test_reproducibility_and_future_horizon(market: OptionsDataDFs) -> None:
    repeat = inverse_random_panel(seed=0)
    shorter = inverse_random_panel(weeks=3)
    for field in ("spot_data", "chain_ts"):
        full = getattr(market, field)
        prefix = getattr(shorter, field)
        pd.testing.assert_frame_equal(full, getattr(repeat, field), check_exact=True)
        pd.testing.assert_frame_equal(full.iloc[:len(prefix)], prefix, check_exact=True)
    other = inverse_random_panel(
        weeks=3,
        seed=1,
    )
    assert not shorter.spot_data.equals(other.spot_data)


def test_implied_and_diffusion_volatility_can_differ() -> None:
    low = inverse_random_panel(
        weeks=1,
        implied_vol=0.30,
    )
    high = inverse_random_panel(
        weeks=1,
        implied_vol=0.55,
        realised_vol=0.30,
    )
    pd.testing.assert_frame_equal(low.spot_data, high.spot_data, check_exact=True)
    assert low.chain_ts.contract.equals(high.chain_ts.contract)
    assert high.chain_ts.mark_price.iloc[0] > low.chain_ts.mark_price.iloc[0]


@pytest.mark.parametrize(
    "field, value",
    [
        ("weeks", 0),
        ("weeks", -1),
        ("weeks", 1.5),
        ("weeks", True),
        ("seed", -1),
        ("seed", 1.5),
        ("seed", False),
        ("implied_vol", 0),
        ("implied_vol", np.inf),
        ("implied_vol", True),
        ("realised_vol", -0.30),
        ("realised_vol", np.nan),
        ("realised_vol", "0.55"),
    ],
)
def test_invalid_simulation_inputs(field: str, value: object) -> None:
    with pytest.raises(ValueError, match=field):
        inverse_random_panel(**{field: value})
