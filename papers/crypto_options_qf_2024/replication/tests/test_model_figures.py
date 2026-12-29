"""Independent value, hedge and breakeven checks for both model exhibits."""

from math import erfc, log, sqrt

import numpy as np
import pytest

from papers.crypto_options_qf_2024.replication import model_figures as model


def _cdf(x):
    return erfc(-x / sqrt(2)) / 2


def _reference(s, strike, days):
    """Undiscounted USD call value, Black delta and net delta from the second normal term."""
    scale = 0.6 * sqrt(days / 365)
    d2 = log(s / strike) / scale - scale / 2
    black = _cdf(d2 + scale)
    return s * black - strike * _cdf(d2), black, strike * _cdf(d2) / s


def _check(name, values, expected):
    err = np.max(np.abs(np.asarray(values) - expected))
    print(f"{name} max absolute error {err:.16g}")
    np.testing.assert_allclose(values, expected, rtol=0, atol=2e-15)


def test_deltas():
    axis = np.linspace(35000, 65000, 1000)
    figure, frames = model.model_figure(1)
    assert len(figure.axes) == 2
    grid = frames["curves"]
    np.testing.assert_array_equal(grid.index, axis)
    all_points = np.append(axis, 50000.0)
    values = model.delta_grid(all_points)
    _, black, net = np.array([_reference(s, 50000, 7) for s in all_points]).T
    for name, reference in (
        ("call_black", black),
        ("call_net", net),
        ("put_black", black - 1),
        ("put_net", net - 50000 / all_points),
    ):
        _check(name, values[name], reference)
        _check("plotted_" + name, grid[name], reference[:-1])


@pytest.mark.parametrize("strike,side", [(50000, "atm"), (45000, "itm")])
def test_one_day_repricing(strike, side):
    figure, frames = model.model_figure(2)
    assert len(figure.axes) == 2
    grid = frames["curves"]
    spots = np.linspace(35000, 65000, 10000)
    np.testing.assert_array_equal(grid.index, spots / 50000 - 1)
    price, black, net = _reference(50000, strike, 7)
    later = np.array([_reference(s, strike, 6)[0] for s in spots])
    for kind, hedge in (("black", black), ("net", net)):
        # Convert the initial BTC receipt to terminal dollars before deducting the call.
        usd = price * (spots / 50000) - later + hedge * (spots - 50000)
        key = f"{side}_{kind}"
        _check(key, grid[key], usd / spots)
        left, right = np.flatnonzero(usd >= 0)[[0, -1]]
        assert 0 < left < right and usd[left - 1] < 0
        np.testing.assert_array_equal(
            frames["profit_grid"].loc[key], spots[[left, right]] / 50000 - 1
        )
        lower, upper = frames["breakevens"].loc[key]
        assert grid.index[left - 1] <= lower <= grid.index[left]
        if key == "itm_black":
            assert right == len(spots) - 1 and usd[right] > 0 and np.isnan(upper)
        else:
            assert usd[right + 1] < 0
            assert grid.index[right] <= upper <= grid.index[right + 1]
        for root in (lower, upper):
            if np.isfinite(root):
                s = 50000 * (1 + root)
                value = price * (1 + root) - _reference(s, strike, 6)[0] + hedge * (s - 50000)
                assert abs(value / s) < 1e-12
