"""Prepared-panel recipes for Figures 3–9. No market history or account simulation."""

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter

from .exhibits import read_prices, require_file
from .specs import MARKS, strategies

START, END = MARKS.clock[[0, -1]]
COLOURS = {"Bear": "#f0acac", "Normal": "#c5e1c0", "Bull": "#409268"}
ACCOUNTS = {4: "overwrite", 5: "funded_put", 6: "straddle_coin", 7: "straddle_usd"}
TENORS = ("1w", "1m", "1q")


def _positive(frame, name):
    if not np.isfinite(frame.to_numpy()).all() or frame.le(0).any().any():
        raise ValueError(f"{name} requires finite positive prices and NAVs")


def _months(prices, benchmark):
    """Classify completed calendar months after observing all returns, for display only."""
    levels = prices.loc[prices.index.is_month_end]
    changes = levels.pct_change(fill_method=None).iloc[1:]
    if len(changes) < 6:
        raise ValueError("Expected at least six complete monthly returns")
    lo, hi = changes[benchmark].quantile([0.16, 0.84])
    if not lo < hi:
        raise ValueError(f"No distinct regime thresholds for {benchmark}")
    tags = np.select(
        [changes[benchmark] <= lo, changes[benchmark] >= hi], ["Bear", "Bull"], "Normal"
    )
    return changes.assign(regime=tags)


def _shade(ax, months):
    for date, label in months.regime.items():
        ax.axvspan(date - pd.offsets.MonthEnd(1), date, color=COLOURS[label], alpha=0.28, lw=0)


def funding(root, coin):
    """Group quoted eight-hour rates and apply the preceding 08:00 call hedge."""
    path = require_file(root, f"{coin}_funding.csv")
    frame = read_prices(path, MARKS.clock, ["index_price", "funding_rate", "call_delta"])
    _positive(frame[["index_price"]], path.name)
    observed = frame.index.hour == 8
    if not np.array_equal(frame.call_delta.notna(), observed) or not (
        frame.loc[observed, "call_delta"].between(0, 1).all()
    ):
        raise ValueError(f"{coin} expected a long call delta only at 08:00 UTC")
    rate = frame.funding_rate
    if not np.isfinite(rate).all() or rate.abs().ge(1).any():
        raise ValueError(f"{coin} requires decimal eight-hour funding rates")
    # Keep the last midnight for display but never sum an incomplete eight-hour block.
    daily = rate.iloc[:-1].resample("8h").mean().resample("D").sum().to_frame("rate")
    delta = frame.loc[observed, "call_delta"]
    daily["prior_delta"] = delta.set_axis(delta.index.normalize()).shift(1)
    daily = daily.iloc[1:].copy()
    daily["long_perpetual"] = -daily.rate
    daily["short_call_hedge"] = -daily.prior_delta * daily.rate
    daily["long_call_hedge"] = -daily.short_call_hedge
    months = _months(frame.loc[frame.index.hour == 0, ["index_price"]], "index_price")
    return rate.to_frame(), daily, months


def _plot_funding(root, figure):
    frames = {}
    axes = figure.subplots(2, 2, sharex="col")
    for j, coin in enumerate(("BTC", "ETH")):
        rate, daily, months = funding(root, coin)
        payments = daily[["long_perpetual", "short_call_hedge", "long_call_hedge"]].cumsum()
        upper, lower = axes[:, j]
        upper.plot(rate.index, rate.funding_rate, lw=0.7)
        upper.set_title(f"{coin} reported eight-hour funding")
        lower.set_title(f"{coin} cumulative funding per coin")
        for key in payments:
            lower.plot(payments.index, payments[key], label=key.replace("_", " "))
        lower.legend()
        for ax in (upper, lower):
            ax.yaxis.set_major_formatter(PercentFormatter(1))
            _shade(ax, months)
        frames.update(
            {
                f"{coin}_quotes": rate,
                f"{coin}_daily": daily,
                f"{coin}_cumulative": payments,
                f"{coin}_months": months,
            }
        )
    return frames


def _scatter(levels, name, frequency):
    dates = levels.index.day_of_week == 2 if frequency == "W-WED" else slice(None)
    returns = np.log(levels.loc[dates, ["index_price", name]]).diff().iloc[1:]
    x, y = returns.to_numpy().T
    design = np.column_stack([np.ones(len(x)), x, x**2])
    coefficients, _, rank, _ = np.linalg.lstsq(design, y, rcond=None)
    if rank != 3 or np.ptp(y) == 0:
        raise ValueError("Quadratic scatter requires varying non-degenerate returns")
    fitted = design @ coefficients
    error = np.sum((y - fitted) ** 2) / np.sum((y - y.mean()) ** 2)
    adjusted = 1 - error * (len(x) - 1) / (len(x) - 3)
    return returns.assign(fitted=fitted), [*coefficients, adjusted]


def _performance(levels):
    years = (levels.index[-1] - levels.index[0]).days / 365.25
    growth = (levels.iloc[-1] / levels.iloc[0]) ** (1 / years) - 1
    vol = np.log(levels).diff().std() * np.sqrt(365)
    return pd.DataFrame(
        {
            "cagr": growth,
            "vol": vol,
            "sharpe_rf0": growth / vol.where(vol > 0),
            "max_drawdown": (levels / levels.cummax() - 1).min(),
        }
    )


def _plot_account(root, number, figure):
    name = ACCOUNTS[number]
    clock = pd.date_range(START + pd.Timedelta(days=1), END, freq="D")
    file = require_file(root, f"BTC_{name}.csv")
    data = read_prices(file, clock, ["index_price", "nav_coin", "nav_usd"])
    _positive(data, file.name)
    if not np.allclose(data.nav_coin * data.index_price, data.nav_usd, rtol=1e-8, atol=1e-8):
        raise ValueError(f"{name} NAV units disagree with the BTC index")
    data["hold_coin"] = 1.0
    data["hold_usd"] = data.index_price
    months = _months(data[["index_price"]], "index_price")
    frames = {"levels": data, "performance": _performance(data.iloc[:, 1:]), "months": months}
    axes = figure.subplots(2, 2)
    fits = {}
    for i, unit in enumerate(("coin", "usd")):
        key, benchmark = f"nav_{unit}", f"hold_{unit}"
        ax, scatter = axes[i]
        _shade(ax, months)
        ax.plot(data.index, data[key], label=name.replace("_", " "))
        ax.plot(data.index, data[benchmark], label="Hold 1 BTC")
        ax.set_title(f"Account value ({'BTC' if i == 0 else 'USD'})")
        ax.legend()
        for frequency in ("D", "W-WED") if number in (4, 5) else ("W-WED",):
            label = f"{unit}_{frequency}"
            values, fits[label] = _scatter(data, key, frequency)
            frames[label] = values
        # The article specifies weekly log returns. Keep the alternative daily arrays above.
        scatter.scatter(values.index_price, values[key], alpha=0.45, s=9)
        curve = values.sort_values("index_price")
        scatter.plot(curve.index_price, curve.fitted, color="#b04015")
        scatter.set(
            xlabel="BTC log return",
            ylabel=f"Strategy log return ({unit})",
            title=f"Wednesday to Wednesday, adjusted R² = {fits[label][-1]:.3f}",
        )
    frames["fits"] = pd.DataFrame(fits, index=["intercept", "linear", "quadratic", "adjusted_r2"]).T
    return frames


def _regime_clock(windows, tenor):
    dates = windows.loc[tenor, ["start", "end"]]
    try:
        first, last = (pd.Timestamp(value) for value in dates)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{tenor} requires dated UTC endpoints") from exc
    if (
        any(str(t.tz) != "UTC" or t != t.normalize() for t in (first, last))
        or first >= last
        or (last - first).days > 3653
    ):
        raise ValueError(f"{tenor} requires increasing UTC midnight endpoints")
    return pd.date_range(first, last, freq="D")


def regime_sharpes(prices, coin):
    """Annualised arithmetic Sharpe contributions on identical month-end samples."""
    months = _months(prices, coin)
    returns = months.drop(columns="regime")
    vol = returns.std(ddof=1)
    if vol.le(0).any():
        raise ValueError("A constant series has no Sharpe ratio")
    parts = returns.groupby(months.regime).sum().T.loc[:, list(COLOURS)]
    parts = parts.div(len(returns)).div(vol, axis=0) * np.sqrt(12)
    total = np.sqrt(12) * returns.mean() / vol
    np.testing.assert_allclose(parts.sum(axis=1), total, rtol=0, atol=1e-12)
    return months, parts.assign(Total=total)


def _plot_regimes(root, coin, figure):
    window_file = require_file(root, f"{coin}_windows.csv")
    windows = pd.read_csv(window_file, index_col="tenor")
    if set(windows.index) != set(TENORS) or not windows.index.is_unique:
        raise ValueError(f"Expected 1w, 1m and 1q periods in {window_file.name}")
    frames = {}
    counts = {}
    axes = figure.subplots(1, 3, sharey=True)
    for ax, tenor in zip(axes, TENORS, strict=True):
        file = require_file(root, f"{coin}_benchmark_strats_a_{tenor}Coin.csv")
        prices = read_prices(file, _regime_clock(windows, tenor), [coin, *strategies(3)])
        _positive(prices, file.name)
        months, scores = regime_sharpes(prices, coin)
        frames[f"{tenor}_months"] = months
        frames[f"{tenor}_sharpe"] = scores
        counts[tenor] = months.regime.value_counts()
        for i, (label, colour) in enumerate({**COLOURS, "Total": "#222222"}.items()):
            pos = np.arange(len(scores)) + (i - 1.5) * 0.21
            ax.barh(pos, scores[label], 0.21, color=colour, label=label)
        ax.set_yticks(range(len(scores)), scores.index)
        ax.set_title(f"{coin}   |   {tenor} roll")
        ax.axvline(0, color="0.5", lw=0.8)
        ax.set_xlabel("Sharpe contribution")
    axes[0].invert_yaxis()
    axes[1].legend(loc="upper center", bbox_to_anchor=(0.5, -0.10), ncols=4)
    frames["counts"] = pd.DataFrame(counts).T
    return frames


def panel_figure(number, root, source):
    """Return a display and the numerical panels to be checked against the selected vintage."""
    figure = Figure(figsize=(13, 7.5), layout="constrained")
    if number == 3:
        frames = _plot_funding(root, figure)
    elif number in ACCOUNTS:
        frames = _plot_account(root, number, figure)
    elif number in (8, 9):
        frames = _plot_regimes(root, "BTC" if number == 8 else "ETH", figure)
    else:
        raise ValueError("Expected Figure 3 through Figure 9")
    figure.suptitle(f"Figure {number}   |   {source}", weight="bold")
    return figure, frames
