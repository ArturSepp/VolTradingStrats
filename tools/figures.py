"""Generate the three synthetic tutorial charts under docs/_static in the current directory."""

from enum import Enum
from pathlib import Path

from matplotlib.figure import Figure
from matplotlib.dates import DateFormatter, MonthLocator

from examples import execution_sensitivity as execution
from examples import inverse_straddles
from examples.replay_portfolio import call_accounts
from vol_trading_strats.backtest.inverse import Ledger
from vol_trading_strats.synthetic import inverse_panel


def inverse_chart(ledgers: dict[str, Ledger]) -> Figure:
    """Plot all hourly coin NAVs from the paid hedge scenarios in lesson five."""
    fig = Figure(figsize=(8.5, 4.5), layout="constrained")
    ax = fig.subplots()
    ink = "#19364b"
    ax.set_title(
        "Weekly short straddles with hourly hedging",
        loc="left",
        color=ink,
        weight="bold",
        pad=14,
        fontsize=14,
    )
    for label, color in (("1.5 bp", "#007568"), ("3.5 bp", "#36569a"), ("5 bp", "#b94914")):
        path = ledgers[label].hourly.nav[inverse_straddles.BOOK]
        ax.plot(
            path.index,
            path,
            label=label,
            color=color,
            linewidth=1.35,
        )
    ax.set_ylabel("NAV in coin", color=ink)
    ax.set_xlabel("Date (UTC)", loc="right", color=ink)
    ax.xaxis.set_major_locator(MonthLocator(interval=2, tz="UTC"))
    ax.xaxis.set_major_formatter(DateFormatter("%b %Y", tz="UTC"))
    ax.margins(x=0.02, y=0.07)
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, pad=6, labelcolor=ink)
    ax.grid(axis="y", color="#dce5eb", linewidth=0.8)
    ax.set_axisbelow(True)
    ax.legend(
        title="Hedge fee",
        frameon=True,
        framealpha=1.0,
        facecolor="white",
        edgecolor="none",
        loc="lower left",
        ncols=3,
        fontsize=9,
        alignment="left",
    )
    return fig


def generate() -> None:
    """Write all tutorial charts relative to the working directory."""
    dest = Path("docs/_static")
    dest.mkdir(parents=True, exist_ok=True)
    ink, teal, orange = "#1c3248", "#007568", "#b94914"

    def canvas(title, xlabel):
        fig = Figure(figsize=(8.5, 3.65), layout="constrained")
        ax = fig.subplots()
        ax.set_title(title, loc="left", color=ink, weight="bold", pad=12, fontsize=13)
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0, pad=7, labelcolor=ink)
        ax.set_xlabel(xlabel, loc="left", labelpad=11, color=ink, fontsize=9)
        ax.set_axisbelow(True)
        return fig, ax

    fig, ax = canvas(
        "Account profit and loss  ·  USD",
        "Synthetic index calls   /   2024 business days at 23:00 UTC",
    )
    for (size, account), color in zip(call_accounts().items(), (teal, orange)):
        x = account.account_ledger.nav - 100_000
        ax.plot(x.index, x, color=color, lw=1.8, label=f"Trade level ${size:,.0f}")
    ax.grid(axis="y", color="#dee6ed", lw=0.8)
    ax.xaxis.set_major_locator(MonthLocator(bymonthday=[1, 15]))
    ax.xaxis.set_major_formatter(DateFormatter("%d %b"))
    ax.legend(frameon=False, ncols=2, loc="upper right", fontsize=9)
    fig.savefig(dest / "size.png", dpi=150, metadata={"Software": None})

    fig, ax = canvas(
        "First entry costs  ·  basis points of NAV",
        "Synthetic weekly inverse straddle   /   signed hedge execution shown separately in the tutorial",
    )
    fills, _ = execution.compare(*inverse_panel())
    costs = execution.first_costs(fills)
    left = 0
    for col, color in zip(("shortfall", "option fee", "hedge fee"), (teal, ink, orange)):
        pieces = costs[col]
        ax.barh(
            ["Mark", "Midpoint", "Sell at bid"],
            pieces,
            left=left,
            label=col.capitalize(),
            color=color,
            height=0.5,
        )
        left = left + pieces
    for i, value in enumerate(left):
        ax.text(value + 0.45, i, f"{value:.2f}", color=ink, va="center", weight="bold")
    ax.set_xlim(0, float(left.max()) + 3.5)
    ax.invert_yaxis()
    ax.legend(frameon=False, loc="upper right", fontsize=9)
    ax.grid(axis="x", color="#dee6ed", lw=0.8)
    fig.savefig(dest / "fills.png", dpi=150, metadata={"Software": None})


    _, _, ledgers = inverse_straddles.calculate()
    inverse_chart(ledgers).savefig(
        dest / "inverse_straddles.png",
        dpi=150,
        metadata={"Software": None},
    )


class Locals(Enum):
    ALL = 1


def run_local(local: Locals) -> None:
    """Generate the complete synthetic figure bundle."""
    if local is not Locals.ALL:
        raise ValueError(f"Unknown figure case {local!r}")
    generate()


if __name__ == '__main__':
    run_local(local=Locals.ALL)
