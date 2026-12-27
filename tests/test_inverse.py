"""Offline invariants for the S1 dependency port."""

from pathlib import Path
import os
import sys
import subprocess
import numpy as np
import pandas as pd
import pytest
import qis
from scipy.stats import norm
from option_chain_analytics import OptionsDataDFs, create_chain_at_time, NearestStrikeOnGrid as Grid

from vol_trading_strats.backtest.backtest_account_portfolio import (
    implement_open_trades_for_account_specs,
    evaluate_portfolio_risk,
)
from vol_trading_strats.backtest.generate_model_portfolio import generate_roll_model_portfolio_frame
from vol_trading_strats.backtest.account_report_data import DeltaType
from tests.inverse_case import H, OPEN, ROLL, END, SPEC, STRAT, panel, run_account, canonical


@pytest.fixture(scope="module")
def data():
    return panel()


@pytest.fixture(scope="module")
def report(data):
    return run_account(data)


def change(data, x):
    return OptionsDataDFs(chain_ts=x, spot_data=data.spot_data, ticker="BTC")


def test_cash_flows_and_close(report):
    # Constant size. Each expiry earns 1000 x (.06 + .04) x .995.
    # The only perp price change is 101 to 102 during hour one.
    p = report.pnl_coin
    h0 = 200 * 103 / 101
    h1 = 200 * 103 / 102
    h2 = 150 * 103 / 102
    assert report.portfolio_delta_hedge_coin.loc[OPEN] == pytest.approx(h0)
    assert p.portfolio_nav.loc[OPEN] == pytest.approx(1000 - 0.0003 * h0, abs=1e-10)
    assert p.cum_option_total_pnl.loc[OPEN + H] == pytest.approx(-0.5)
    assert p.cum_option_total_pnl.loc[ROLL] == pytest.approx(99.5)
    assert p.cum_option_total_pnl.loc[END] == pytest.approx(199.0)
    assert report.last_portfolio.empty and report.portfolio_delta_hedge_coin.loc[END] == 0.0
    cost = 0.0003 * (h0 + (h0 - h1) + (h1 - h2) + h2)
    assert p.delta_tr_costs.sum() == pytest.approx(cost)
    expected = 1000 + 199 + h0 / 102 - cost - h1 * 0.00045 - h2 * 0.001
    assert abs(p.portfolio_nav.loc[END] - expected) < 1e-10


def test_funding_posts_on_prior_hedge_and_skips_gap(data, report):
    f = report.pnl_coin.delta_funding_costs
    assert f.loc[OPEN + 8 * H] == pytest.approx(-200 * 103 / 102 * 0.00045)
    assert data.get_time_slice(timestamp=OPEN + 16 * H).empty
    assert data.get_funding_rate(freq="h", index=f.index).loc[OPEN + 16 * H] == pytest.approx(0.01)
    assert f.loc[OPEN + 16 * H] == 0
    assert f.loc[END] == pytest.approx(-150 * 103 / 102 * 0.001)
    assert f.ne(0).sum() == 2


def test_canonical_trade_log_and_nav(report):
    for name, csv in canonical(report).items():
        assert csv == (Path(__file__).parent / "fixtures" / (name + ".csv")).read_text()


def test_forward_perpetual_and_normal_delta(data):
    # Spot 100, forward 103, perpetual 101. Price a call from a known
    # normal standard deviation and recover its delta via vanilla-option-pricers.
    v = data.get_time_slice(timestamp=OPEN).loc[["BTC-20240112-C-100"]].copy()
    pos = pd.DataFrame(dict(contract=v.index, num_contracts=[2.0]))
    vol = 12.0
    d = 3.0 / vol
    v["mark_price"] = (3 * norm.cdf(d) + vol * norm.pdf(d)) / 103
    dc, du, *_ = evaluate_portfolio_risk(v, pos, OPEN, delta_type=DeltaType.NORMAL)
    assert dc == pytest.approx(2 * norm.cdf(d), abs=1e-7)
    assert du == pytest.approx(dc * 103)
    assert evaluate_portfolio_risk(v, pos, OPEN, perp_price=101)[1] == pytest.approx(2 * 0.65 * 101)
    assert run_account(data, False).portfolio_delta_hedge_coin.loc[OPEN] == pytest.approx(200)


@pytest.mark.parametrize("f,near,below,above", [(103, 100, 100, 110), (97, 100, 90, 100)])
def test_grid_direction(data, f, near, below, above):
    source = change(data, data.chain_ts.assign(forward_price=float(f)))
    sl = create_chain_at_time(source, OPEN).expiry_slices["12Jan2024"]
    for side, k in [(Grid.NEAREST, near), (Grid.BELOW, below), (Grid.ABOVE, above)]:
        assert sl.get_atm_call_id(side) == f"BTC-20240112-C-{k}"
        assert sl.get_atm_put_id(side) == f"BTC-20240112-P-{k}"


@pytest.mark.parametrize("legacy,count", [(True, 1), (False, 2)])
def test_duplicate_leg_on_thin_grid(data, legacy, count):
    thin = change(data, data.chain_ts[data.chain_ts.strike.round().isin([100, 110])])
    same = STRAT._replace(option_types=("C", "C"), sizes=(-1.0, 2.0), leg_names=("first", "second"))
    x = generate_roll_model_portfolio_frame(
        ["12Jan2024"], OPEN, thin, same, legacy_selection=legacy
    )
    assert list(x.contract) == ["BTC-20240112-C-100", "BTC-20240112-C-110"][:count]
    assert x["size"].tolist() == ([2.0] if legacy else [-1.0, 2.0])


@pytest.mark.parametrize("oi", [0.0, np.nan])
def test_asymmetric_atm_and_forward_fallback(data, oi):
    x = data.chain_ts.copy()
    x = x.loc[~((x.optiontype == "C") & (x.strike == 100))].copy()
    x["open_interest"] = oi
    x["forward_price"] = np.where(x.optiontype == "P", 101.0, 105.5)
    source = change(data, x)
    sl = create_chain_at_time(source, OPEN).expiry_slices["12Jan2024"]
    assert sl.forward == pytest.approx((5 * 101 + 4 * 105.5) / 9)
    assert sl.get_atm_put_id(Grid.NEAREST) == "BTC-20240112-P-100"
    # Only strikes 90 and 110 surround the missing 100 call.
    assert sl.get_atm_call_id(Grid.NEAREST) == "BTC-20240112-C-90"


def test_chain_clock_and_no_lookahead(data):
    assert create_chain_at_time(data, OPEN).value_time == OPEN
    assert create_chain_at_time(data, OPEN - H, time_selection="previous") is None
    assert create_chain_at_time(data, OPEN + 7 * H) is None
    previous = create_chain_at_time(data, OPEN + 7 * H, time_selection="previous")
    assert previous.value_time == OPEN + H
    assert (
        previous.get_atm_put_id(slice_id="12Jan2024", nearest_strike_on_grid=Grid.NEAREST)
        == "BTC-20240112-P-100"
    )


def execute(quote, side, ba=False):
    adds = pd.DataFrame(dict(contract=quote.index, allocated_size=side))
    return implement_open_trades_for_account_specs(
        SPEC._replace(is_trade_at_bid_ask=ba), adds, quote, 1000.0, 0.0, 4937.0, 0.0
    ).execution_price_coin.to_numpy()


def test_4875_premium_and_signed_fills():
    q = pd.DataFrame(
        dict(
            mark_price=[0.03952055, 0.05231873],
            bid_price=[0.0345, 0.027],
            ask_price=[0.0395, 0.120],
            usd_multiplier=[4937.0, 4937.0],
        ),
        index=["4875-P", "4875-C"],
    )
    assert (0.5 * (q.ask_price + q.bid_price)).sum() == pytest.approx(0.1105)
    assert execute(q, [-1, -1]).sum() == pytest.approx(0.0913800836, abs=1e-10)
    np.testing.assert_allclose(execute(q, [-1, 1], True), [0.0345 * 0.995, 0.120 * 1.005])
    q.loc["4875-P", "ask_price"] = np.nan
    q.loc["4875-C", "bid_price"] = np.nan
    np.testing.assert_allclose(execute(q, [1, -1]), [0.03952055 * 1.005, 0.05231873 * 0.995])
    assert np.isnan(execute(q, [1, -1], True)).all()


def test_hourly_annualization_and_rf0(report):
    r = qis.to_returns(report.get_navs_usd(freq=None), is_log_returns=True)
    unscaled = qis.compute_ewm_vol(
        data=r, span=168, mean_adj_type=qis.MeanAdjType.EWMA, annualize=False
    )
    np.testing.assert_allclose(report.get_usd_nav_vol(freq=None), unscaled * np.sqrt(8760))
    for label in [qis.PerfStatsLabels.DETAILED_SHARPE_RF0, qis.PerfStatsLabels.DETAILED_WITH_DD]:
        assert qis.PerfStat.SHARPE_RF0 in label.value


def test_offline_import_without_renderers(tmp_path):
    code = """
import sys
for name in ('pybloqs', 'pypdf', 'sqlalchemy', 'pyarrow'):
    sys.modules[name] = None
from vol_trading_strats import backtest_account_portfolio, backtest_inverse
from papers.inverse_options_qf_2023.replication import run
assert callable(run.offline)
assert callable(backtest_inverse) and callable(backtest_account_portfolio)
"""
    subprocess.run([sys.executable, "-B", "-c", code],
                   cwd=Path(__file__).resolve().parents[1],check=True)


def test_joint_strike_when_opposite_iv_is_missing(data):
    # Opposite put has a priced but IV-incomplete market. The filtered call
    # still sets the ATM strike for the historical straddle.
    x = data.chain_ts.assign(forward_price=97.0)
    x.loc[(x.optiontype == "P") & (x.strike == 100), "ask_iv"] = np.nan
    d = change(data, x)

    def selected(legacy):
        return generate_roll_model_portfolio_frame(
            ["12Jan2024"], OPEN, d, STRAT, legacy_selection=legacy
        ).contract.tolist()

    assert selected(True) == ["BTC-20240112-P-100", "BTC-20240112-C-100"]
    assert selected(False) == ["BTC-20240112-P-90", "BTC-20240112-C-100"]


def test_midnight_cutoff(data):
    from vol_trading_strats.backtest.backtest_account_portfolio import backtest_account_portfolio
    from vol_trading_strats.backtest.generate_model_portfolio import generate_model_portfolio

    stop = OPEN + 16 * H
    period = qis.TimePeriod(OPEN - 8 * H, stop)
    model = generate_model_portfolio(data, period, STRAT, is_apply_open_interest_filter=False)
    r = backtest_account_portfolio(
        data,
        model,
        SPEC,
        STRAT,
        period,
        account_portfolio_event_freq="h",
        hour_offset=None,
        exact_hourly_end=True,
    )
    assert len(r.pnl_coin) == 25 and r.pnl_coin.index[-1] == stop


def test_daily_crypto_metrics():
    from papers.inverse_options_qf_2023.replication.tables import metrics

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
