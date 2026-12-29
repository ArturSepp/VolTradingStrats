"""The original QF figure conventions for supplied panels, separate from trade accounting."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import qis
from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter

from . import panels, validation
from .exhibits import read_prices, require_file
from .specs import MARKS, strategies

_QUANTILES = (0.0, 0.17, 0.83, 1.0)
_COLORS = {"Bear": "salmon", "Normal": "yellowgreen", "Bull": "darkgreen"}
_DAYS = MARKS.clock[24::24]


def _bands(spot, end, axes):
    """Classify display intervals ex post. Match the 2024 month-end and edge timestamps."""
    first = spot.index[0]
    edges = pd.date_range(first.normalize(), end.normalize(), freq="ME")
    dates = pd.DatetimeIndex([first, *edges[(edges > first) & (edges < end)], end])
    changes = spot.reindex(dates, method="ffill").pct_change(fill_method=None).iloc[1:]
    labels = pd.qcut(changes, _QUANTILES, labels=list(_COLORS))
    for start, stop, label in zip(dates[:-1], dates[1:], labels, strict=True):
        for ax in axes:
            ax.axvspan(start, stop, color=_COLORS[label], lw=0, alpha=0.25)
    return pd.DataFrame({"start": dates[:-1], "index_return": changes, "regime": labels})


def _funding(root, coin, axes):
    path = require_file(root, f"{coin}_funding.csv")
    frame = read_prices(path, MARKS.clock, ["index_price", "funding_rate", "call_delta"])
    panels._positive(frame[["index_price"]], path.name)
    observed = frame.index.hour == 8
    if not np.array_equal(frame.call_delta.notna(), observed) or not (
        frame.loc[observed, "call_delta"].between(0, 1).all()
    ):
        raise ValueError(f"{coin} requires a raw long call delta at each 08:00 UTC only")
    rate = frame.funding_rate
    if rate.dropna().abs().ge(1).any() or rate.iloc[[0, -1]].isna().any():
        raise ValueError(f"{coin} requires decimal funding quotes including both endpoints")

    # The original sum skips absent blocks, including wholly unobserved days.
    # Preserve hourly gaps and report daily coverage.
    daily = rate.resample("8h").mean().resample("D").sum().to_frame("rate")
    daily["quote_count"] = rate.resample("D").count()
    daily["hedge_time"] = daily.index + pd.Timedelta(hours=8)
    delta = frame.loc[observed, "call_delta"]
    daily["prior_delta"] = delta.reindex(daily.hedge_time).shift(1, fill_value=0).values
    daily["long_perpetual"] = -daily.rate
    daily["short_call_hedge"] = -daily.rate * daily.prior_delta
    daily["long_call_hedge"] = -daily.short_call_hedge
    flows = ["long_perpetual", "short_call_hedge", "long_call_hedge"]
    cumulative = daily[flows].cumsum()
    cumulative.insert(0, "hedge_time", daily.hedge_time)
    top, bottom = axes
    months = _bands(frame.index_price, daily.hedge_time.iloc[-1], axes)
    top.plot(rate.index, rate, lw=0.65, label=f"Mean {rate.mean():.4%}, last {rate.iloc[-1]:.4%}")
    top.set_title(f"{coin} reported eight-hour funding")
    bottom.set_title(f"{coin} cumulative funding per coin")
    for key in flows:
        clock = daily.index if key == "long_perpetual" else daily.hedge_time
        label = f"{key.replace('_', ' ')} {cumulative[key].iloc[-1]:.2%}"
        bottom.plot(clock, cumulative[key], label=label)
    for ax in axes:
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.legend(fontsize=8)
    return {
        f"{coin}_quotes": rate.to_frame(),
        f"{coin}_daily": daily,
        f"{coin}_cumulative": cumulative,
        f"{coin}_months": months,
    }


def _account_levels(root, number):
    """Take one native straddle account. The deposit stays in its opening units."""
    path = require_file(root, f"BTC_{panels.ACCOUNTS[number]}.csv")
    if number in (4, 5):
        clock = _DAYS + pd.Timedelta(hours=8)
        frame = read_prices(path, clock, ["index_price", "nav_coin", "nav_usd"])
        if not np.allclose(frame.nav_coin * frame.index_price, frame.nav_usd, rtol=1e-8, atol=1e-8):
            raise ValueError(f"{path.name} NAV units disagree with the BTC index")
    elif number == 6:
        frame = read_prices(path, _DAYS, ["index_price", "nav_coin"])
        if not np.isclose(frame.nav_coin.iloc[0], 1, atol=1e-12, rtol=0):
            raise ValueError("Figure 6 requires the account scaled to one initial BTC")
        frame["nav_usd"] = frame.index_price.iloc[0] + (frame.nav_coin - 1) * frame.index_price
    else:
        frame = read_prices(path, _DAYS, ["index_price", "nav_usd"])
        panels._positive(frame, path.name)
        deposit = frame.nav_usd.iloc[0]
        frame["nav_coin"] = (
            deposit / frame.index_price.iloc[0] + (frame.nav_usd - deposit) / frame.index_price
        )
    panels._positive(frame, path.name)
    return frame.assign(hold_coin=1.0, hold_usd=frame.index_price)


def _account_sample(data, weekly):
    if not weekly:
        return data.pct_change(fill_method=None).iloc[1:]
    # The historical join extended the hourly spot clock to 23:00, past the last
    # midnight NAV. Only the sampled dates matter. Carry NAV *after* sampling.
    end = data.index[-1] + pd.Timedelta(hours=23)
    wednesdays = data.index[data.index.day_of_week == 2]
    dates = pd.DatetimeIndex([data.index[0], *wednesdays, end])
    sample = data.reindex(dates)
    sample.loc[end, "index_price"] = data.index_price.iloc[-1]
    return sample.ffill().pct_change(fill_method=None).iloc[1:]


def _accounts(root, number, figure):
    levels = _account_levels(root, number)
    weekly = number in (6, 7)
    sample = _account_sample(levels[["index_price", "nav_coin", "nav_usd"]], weekly)
    axes = figure.subplots(2, 2)
    frames = {
        "levels": levels,
        "performance": panels._performance(
            levels[["nav_coin", "nav_usd", "hold_coin", "hold_usd"]]
        ),
        "months": _bands(levels.index_price, sample.index[-1], axes[:, 0]),
    }
    fits = {}
    frequency = "W-WED" if weekly else "D"
    name = panels.ACCOUNTS[number].replace("_", " ")
    for (ax, scatter), unit, currency in zip(axes, ("coin", "usd"), ("BTC", "USD"), strict=True):
        key = f"nav_{unit}"
        ax.plot(levels.index, levels[key], label=name)
        ax.plot(levels.index, levels[f"hold_{unit}"], label="Hold 1 BTC")
        ax.set_title(f"Account value ({currency})")
        ax.legend()
        x, y = sample.index_price.to_numpy(), sample[key].to_numpy()
        design = np.column_stack([np.ones(len(x)), x, x**2])
        coef, _, rank, _ = np.linalg.lstsq(design, y, rcond=None)
        if rank != 3 or np.ptp(y) == 0:
            raise ValueError("Historical scatter requires varying non-degenerate returns")
        fitted = design @ coef
        r2 = 1 - np.sum((y - fitted) ** 2) / np.sum((y - y.mean()) ** 2)
        tag = f"{unit}_{frequency}"
        fits[tag] = [*coef, r2]
        frames[tag] = sample[["index_price", key]].assign(fitted=fitted)
        order = np.argsort(x)
        scatter.scatter(x, y, s=8, alpha=0.45)
        scatter.plot(x[order], fitted[order], color="navy")
        scatter.set(
            xlabel="BTC simple return",
            ylabel=f"Strategy simple return ({currency})",
            title=f"{frequency} with endpoints, R² = {r2:.3f}",
        )
        scatter.xaxis.set_major_formatter(PercentFormatter(1))
        scatter.yaxis.set_major_formatter(PercentFormatter(1))
    frames["fits"] = pd.DataFrame(fits, index=["intercept", "linear", "quadratic", "r2"]).T
    return frames


def _regimes(root, coin, figure):
    windows = pd.read_csv(require_file(root, f"{coin}_windows.csv"), index_col="tenor")
    if set(windows.index) != set(panels.TENORS) or not windows.index.is_unique:
        raise ValueError("Supply unique 1w, 1m and 1q periods")
    classifier = qis.BenchmarkReturnsQuantilesRegime(
        freq="ME", return_type=qis.ReturnTypes.RELATIVE, q=np.array(_QUANTILES)
    )
    perf = qis.PerfParams(
        freq_vol="D", freq_reg="W-WED", freq_drawdown="D", sharpe_convention=qis.SharpeConvention.PA
    )
    kind = qis.RegimeData.REGIME_SHARPE
    frames, counts = {}, {}
    axes = figure.subplots(1, 3, sharey=True)
    for ax, tenor in zip(axes, panels.TENORS, strict=True):
        path = require_file(root, f"{coin}_benchmark_strats_a_{tenor}Coin.csv")
        prices = read_prices(path, panels._regime_clock(windows, tenor), [coin, *strategies(3)])
        panels._positive(prices, path.name)
        months = classifier.compute_sampled_returns_with_regime_id(
            prices=prices, benchmark=coin, include_start_date=True, include_end_date=True
        ).iloc[1:]
        _, attribution = classifier.compute_regimes_pa_perf_table(
            prices=prices, benchmark=coin, perf_params=perf, additive_pa_returns_to_pa_total=True
        )
        values = attribution[kind].loc[prices.columns]
        values = values.rename(columns=lambda c: c.removesuffix(kind.value))
        values = values[list(_COLORS)]
        total = panels._performance(prices).sharpe_rf0
        if not np.isfinite(values.values).all() or not np.allclose(
            values.sum(axis=1), total, rtol=1e-10, atol=1e-10
        ):
            raise ValueError(
                f"{tenor} contributions do not reconcile to annual growth over volatility"
            )
        frames[f"{tenor}_months"] = months
        frames[f"{tenor}_sharpe"] = values.assign(Total=total)
        counts[tenor] = months.regime.value_counts()
        # Stack negative and positive components separately and mark the signed total.
        pos = np.arange(len(values))
        left = values.clip(upper=0).sum(axis=1)
        for label, color in _COLORS.items():
            segment = values[label].clip(upper=0)
            ax.barh(pos, -segment, left=left, color=color, height=0.55)
            left = left - segment
        for label, color in _COLORS.items():
            segment = values[label].clip(lower=0)
            ax.barh(pos, segment, left=left, color=color, height=0.55, label=label)
            left = left + segment
        ax.axvline(0, color="orange", lw=1)
        ax.plot(total, pos, "|", color="black", ms=10, markeredgewidth=2, label="Total")
        ax.set_yticks(pos, values.index)
        ax.set_title(f"{coin}   |   {tenor} roll")
        ax.set_xlabel("Sharpe contribution")
    axes[0].invert_yaxis()
    axes[1].legend(loc="upper center", bbox_to_anchor=(0.5, -0.10), ncols=4)
    frames["counts"] = pd.DataFrame(counts).T[list(_COLORS)]
    return frames


def generate_historical(exhibit: str, manifest: Path | None, output: Path):
    """Write historical display arrays only after all inputs and calculations succeed."""
    if exhibit not in {f"figure-{n}" for n in range(3, 10)}:
        raise ValueError("Historical reporting covers Figures 3–9 only")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose an empty --output directory.")
    if manifest is None:
        raise ValueError("Historical figures require --inputs with a private copy of market.json")
    root = validation.paths("panels", output, manifest)["panels"]
    synthetic = validation.read_manifest(manifest, panels=True).get("synthetic", False)
    source = "Synthetic example only" if synthetic else "Supplied panels"
    number = int(exhibit.split("-")[1])
    figure = Figure(figsize=(13, 7.5), layout="constrained")
    if number == 3:
        frames = {}
        axes = figure.subplots(2, 2, sharex="col")
        for i, coin in enumerate(("BTC", "ETH")):
            frames.update(_funding(root, coin, axes[:, i]))
        method = "Eight-hour block means, terminal group included, preceding 08:00 UTC hedge"
        limit = "Daily call paths require supplied deltas. Missing rate blocks are skipped."
    elif number < 8:
        frames = _accounts(root, number, figure)
        method = (
            "08:00 UTC daily simple returns"
            if number < 6
            else "Opening deposit plus translated P&L, Wednesday simple returns with both edges"
        )
        limit = "Supplied account levels only. Trades and separate P&L components are unverified."
        if number in (6, 7):
            limit += " The last partial interval carries the preceding sampled NAV for display."
    else:
        frames = _regimes(root, "BTC" if number == 8 else "ETH", figure)
        method = "Month ends and edges, 17/83 percentiles, annual growth over daily log volatility"
        limit = "Descriptive attribution from supplied levels. No trade reconstruction."
    figure.suptitle(f"Figure {number}   |   Historical conventions   |   {source}", weight="bold")
    record = {
        "exhibit": exhibit,
        "mode": "historical",
        "source": source,
        "method": method,
        "limitations": limit,
        "rows": {k: len(v) for k, v in frames.items()},
    }
    output.mkdir(exist_ok=True, parents=True)
    for name, frame in frames.items():
        frame.to_csv(output / f"{name}.csv")
    figure.savefig(output / f"{exhibit}.png", dpi=150)
    (output / "result.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"{exhibit} | Historical conventions | {source} | {output}")
