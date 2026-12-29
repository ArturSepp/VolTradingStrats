"""Exercise the inverse order contract and annualisation on portable inputs."""

import numpy as np
import pandas as pd
import pytest

import vol_trading_strats as ss
from papers.crypto_options_qf_2024.replication import run
from papers.crypto_options_qf_2024.replication.specs import QUOTED, STRADDLE


def test_offsetting_roll_errors_cannot_hide_in_series_totals():
    data, orders = run.fixture()
    data.spot_data = data.spot_data.iloc[:337]
    r = ss.backtest_inverse(
        data, orders.iloc[:2], STRADDLE, QUOTED, ss.Funding.PRIOR, usd=False, liquidate=True
    )
    # Preserve both roll NAVs, all hourly rows and the grand totals for both categories.
    r.rolls.loc[0, "option"] += 0.01
    r.rolls.loc[0, "perp"] -= 0.01
    r.rolls.loc[1, "option"] -= 0.01
    r.rolls.loc[1, "perp"] += 0.01
    with pytest.raises(ArithmeticError, match="roll flows"):
        r.check()


def test_separate_inverse_order_contract_and_partial_terminal_policy():
    data, orders = run.fixture()
    data.spot_data = data.spot_data.iloc[:100]

    def book(log, books=STRADDLE, mode=ss.Funding.PRIOR, liquidate=False):
        return ss.backtest_inverse(data, log, books, QUOTED, mode, usd=False, liquidate=liquidate)

    with pytest.raises(ValueError, match="dated"):
        # Account events cannot substitute for dated inverse tickets.
        book(pd.DataFrame([{
            "timestamp": orders.entry.iloc[0], "log_type_model": "add",
            "trade_id": "p1", "contract": "BTC-20240112-P-100", "allocated_size": -1.0,
        }]))
    first = orders.iloc[:1]
    with pytest.raises(ValueError, match="identifiers"):
        book(first, {"x": {"missing": 1}})
    with pytest.raises(ValueError, match="funding"):
        book(first, mode=ss.Funding.LEGACY)
    with pytest.raises(ValueError, match="partial"):
        book(first, liquidate=True)
    r = book(first)
    assert r.hourly.hedge.iloc[-1].abs().sum() > 0
    r.rolls.loc[0, "option"] += 0.01
    r.rolls.loc[0, "perp"] -= 0.01
    with pytest.raises(ArithmeticError, match="roll flows"):
        r.check()


def test_daily_crypto_metrics():
    from papers.crypto_options_qf_2024.replication.tables import metrics

    t = pd.date_range("2022-01-01", periods=450, freq="D", tz="UTC")
    n = np.arange(len(t))
    x = pd.DataFrame(
        {
            "a": np.exp(0.001 * n + 0.03 * np.sin(n)),
            "b": np.exp(0.002 * n + 0.02 * np.sin(0.3 * n)),
        },
        index=t,
    )
    fields = metrics(x)
    v = np.std(np.diff(np.log(x.a)), ddof=1) * np.sqrt(365)
    g = (x.a.iloc[-1] / x.a.iloc[0]) ** (365.25 / 449) - 1
    assert fields.loc["a", "vol"] == pytest.approx(100 * v)
    assert fields.loc["a", "sharpe"] == pytest.approx(g / v)
    w = x.loc[t.day_of_week == 2].pct_change().dropna()
    slope, intercept = np.polyfit(w.a, w.b, 1)
    assert fields.loc["b", "alpha"] == pytest.approx(5200 * intercept)
    assert fields.loc["b", "beta"] == pytest.approx(slope)
