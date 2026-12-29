"""QF performance measures from daily UTC NAVs."""

import numpy as np
import pandas as pd
import qis


def metrics(x):
    """Use the QF calendar, RF0 and whole Wednesday-to-Wednesday returns."""
    stat = qis.PerfStat
    daily = qis.compute_ra_perf_table(x, perf_params=qis.PerfParams(freq="D"))
    w = x.loc[x.index.day_of_week == 2]
    weekly = qis.compute_ra_perf_table_with_benchmark(
        w, benchmark=w.columns[0], is_log_returns=False, perf_params=qis.PerfParams(freq="W-WED")
    )
    log = qis.to_returns(x, is_log_returns=True, drop_first=True)
    g = daily[stat.PA_RETURN.to_str()]
    vol = daily[stat.VOL.to_str()]
    ratio = daily[stat.SHARPE_RF0.to_str()]
    # Keep calendar and Sharpe conventions explicit across qis upgrades.
    growth = x.iloc[-1] / x.iloc[0]
    np.testing.assert_allclose(
        g, growth ** (365.25 / (x.index[-1] - x.index[0]).days) - 1, atol=1e-12
    )
    np.testing.assert_allclose(vol, log.std() * np.sqrt(365), atol=1e-12)
    np.testing.assert_allclose(ratio, g / vol, atol=1e-12)
    np.testing.assert_allclose(
        weekly[stat.ALPHA_AN.to_str()], 52 * weekly[stat.ALPHA.to_str()], atol=1e-12
    )
    return pd.DataFrame(
        {
            "total": daily[stat.TOTAL_RETURN.to_str()] * 100,
            "cagr": g * 100,
            "vol": vol * 100,
            "sharpe": ratio,
            "maxdd": daily[stat.MAX_DD.to_str()] * 100,
            "skew": log.skew(),
            "alpha": weekly[stat.ALPHA_AN.to_str()] * 100,
            "beta": weekly[stat.BETA.to_str()],
            "r2": weekly[stat.R2.to_str()] * 100,
        }
    )


def daily_path(nav):
    """Cash before the first Friday trade and after final liquidation."""
    days = pd.date_range(nav.index[0].floor("D"), nav.index[-1].ceil("D"), freq="D")
    return nav.reindex(days, method="ffill").fillna(1.0)


def drawdown(x):
    return (x / x.cummax() - 1).min()


def weekly_stats(book, prices, mode, outside):
    from vol_trading_strats.backtest.inverse import FLOWS

    x = book.rolls
    cash = x[list(FLOWS)].div(x.start_nav, axis=0)
    nav = book.hourly.nav.iloc[:, 0]
    days = daily_path(nav)
    w = pd.Series(np.r_[1.0, x.end_nav], index=prices.index[::168])
    ret = qis.to_returns(w, is_log_returns=False, drop_first=True).to_numpy().reshape(-1)
    np.testing.assert_allclose(ret, cash.sum(axis=1), rtol=1e-10, atol=1e-10)
    year = 365.25 / (nav.index[-1] - nav.index[0]).days
    g = nav.iloc[-1] ** year - 1
    vol = qis.to_returns(days, is_log_returns=True, drop_first=True).std() * np.sqrt(365)
    annual = cash.drop(columns="entry_vs_mark").mean() * 52
    if not outside:
        annual = annual.rename({"hedge_fee": "hedge_charge", "option_fee": "option_charge"})
        return dict(
            rolls=len(x),
            total=100 * (nav.iloc[-1] - 1),
            cagr=100 * g,
            preclose_cagr=100 * (x.preclose_nav.iloc[-1] ** year - 1),
            vol=100 * vol,
            sharpe=g / vol,
            maxdd=100 * drawdown(days),
            turnover=x.turnover.mean(),
            missing_option_hours=x.missing_option_hours.sum(),
            proxy_funding_hours=x.proxy_funding_hours.sum(),
            fixed_funding_total=100 * cash.funding.sum(),
            annual_mean_net=5200 * ret.mean(),
            **{"annual_mean_" + k: v * 100 for k, v in annual.items()},
        ), days
    excess = ret - ret.mean()
    var = sum(
        np.dot(excess[j:], excess[: len(ret) - j]) * (1 if j == 0 else 2 * (1 - j / 5))
        for j in range(5)
    )
    bench = prices.index_price.iloc[::168].pct_change().dropna().to_numpy()
    result = dict(
        rolls=len(x),
        total=nav.iloc[-1] - 1,
        cagr=g,
        vol=vol,
        qf_sharpe=g / vol,
        weekly_sharpe=np.sqrt(52) * ret.mean() / ret.std(ddof=1),
        weekly_vol=np.sqrt(52) * ret.std(ddof=1),
        nw_t=ret.sum() / np.sqrt(var),
        hourly_dd=drawdown(pd.Series(np.r_[1.0, nav])),
        daily_dd=drawdown(days),
        weekly_dd=drawdown(w),
        weekly_turnover=x.turnover.mean(),
        net_mean=52 * ret.mean(),
        win_fraction=(ret > 0).mean(),
        worst_week=ret.min(),
        best_week=ret.max(),
        **annual.to_dict(),
        beta=np.dot(excess, bench) / np.sum((bench - bench.mean()) ** 2),
    )
    if mode == "base":
        result["ci_low"], result["ci_high"] = sharpe_interval(ret)
    return result, days


def sharpe_interval(returns):
    """Stationary bootstrap, expected block length four weeks."""
    rng = np.random.default_rng(20261218)
    n = len(returns)
    sample = rng.integers(n, size=(20000, n))
    stay = rng.random(sample.shape) >= 0.25
    for j in range(1, n):
        use = stay[:, j]
        sample[use, j] = (1 + sample[use, j - 1]) % n
    x = returns[sample]
    return np.quantile(np.sqrt(52) * x.mean(axis=1) / x.std(axis=1, ddof=1), [0.025, 0.975])
