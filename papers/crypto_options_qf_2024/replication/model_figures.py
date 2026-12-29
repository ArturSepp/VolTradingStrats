"""Figures 1 and 2 of Lucic and Sepp (2024). Prices in BTC per unit of underlying."""

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter
from scipy.optimize import brentq

from vol_trading_strats.synthetic import inverse_quote

INITIAL = 50_000.0
VOL = 0.60
MATURITY = 7 / 365
ELAPSED = 1 / 365


def delta_grid(forward):
    """Hold the strike fixed while varying the forward, with zero discounting."""
    data = {}
    for right, sign in (("call", 1), ("put", -1)):
        premium, black = inverse_quote(forward, INITIAL, sign, VOL * np.sqrt(MATURITY))
        data[f"{right}_black"] = black
        data[f"{right}_net"] = black - premium
    return pd.DataFrame(data, index=pd.Index(forward, name="forward_usd"))


def pnl_grid(spot):
    """Short one call, static inception hedge, no carry, hedge costs or rebalancing."""
    data = {}
    for label, strike in (("atm", INITIAL), ("itm", 0.9 * INITIAL)):
        initial, delta = inverse_quote(INITIAL, strike, 1, VOL * np.sqrt(MATURITY))
        final, _ = inverse_quote(spot, strike, 1, VOL * np.sqrt(MATURITY - ELAPSED))
        for kind, hedge in (("black", delta), ("net", delta - initial)):
            data[f"{label}_{kind}"] = initial - final + hedge * (spot - INITIAL) / spot
    return pd.DataFrame(data, index=pd.Index(spot / INITIAL - 1, name="btc_return"))


def model_figure(number):
    """Return all sampled values, including the grid bounds of each profit region."""
    fig = Figure(figsize=(11, 4.4), layout="constrained")
    bounds = {}
    roots = {}
    if number == 1:
        grid = delta_grid(np.linspace(0.7 * INITIAL, 1.3 * INITIAL, 1000))
        panels = (("call", "Call"), ("put", "Put"))
        title = "Black and net deltas at a fixed strike of $50,000"
    elif number == 2:
        grid = pnl_grid(np.linspace(0.7 * INITIAL, 1.3 * INITIAL, 10_000))
        panels = (("atm", "ATM call, K = $50,000"), ("itm", "ITM call, K = $45,000"))
        title = "One-day P&L of a hedged short call"
    else:
        raise ValueError("Expected Figure 1 or 2")
    fig.suptitle(f"Figure {number}   |   {title}", weight="bold")
    for ax, (key, heading) in zip(fig.subplots(1, 2), panels, strict=True):
        ax.set_title(heading)
        ax.axhline(0, color="0.5", lw=0.8)
        ax.grid(alpha=0.2)
        for kind, color in (("black", "#23558d"), ("net", "#c45519")):
            name = f"{key}_{kind}"
            values = grid[name]
            label = kind.capitalize() + " delta"
            if number == 2:
                positive = values.index[values >= 0]
                lower, upper = positive[0], positive[-1]
                bounds[name] = (lower, upper)

                def pnl(r, curve=name):
                    return pnl_grid(np.array([INITIAL * (1 + r)]))[curve].iloc[0]

                left = brentq(pnl, -0.30, 0) if values.iloc[0] < 0 else np.nan
                right = brentq(pnl, 0, 0.30) if values.iloc[-1] < 0 else np.nan
                roots[name] = (left, right)
                high = f"{right:.2%}" if np.isfinite(right) else "no upper root in grid"
                label += f"  ({left:.2%}, {high})"
            ax.plot(grid.index, values, color=color, label=label, lw=1.8)
        if number == 1:
            ax.set(xlabel="Forward (USD per BTC)", ylabel="Delta")
            ax.xaxis.set_major_formatter("{x:,.0f}")
        else:
            ax.set(xlabel="BTC price change", ylabel="P&L (BTC)", ylim=(-0.30, 0.05))
            ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.legend(loc="lower right", fontsize=9)
    frames = {"curves": grid}
    if bounds:
        frames["profit_grid"] = pd.DataFrame(bounds, index=["lower", "upper"]).T
        frames["breakevens"] = pd.DataFrame(roots, index=["lower", "upper"]).T
    return fig, frames
