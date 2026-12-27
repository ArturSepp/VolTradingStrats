"""Demonstrate inverse option accounting on synthetic observations only."""

import argparse
from pathlib import Path


from vol_trading_strats.backtest.inverse import backtest_inverse
from vol_trading_strats.synthetic import inverse_panel

from .specs import STRADDLE, WEEKS
from .tables import metrics



def fixture():
    """Keep the study entry point tied to the installed synthetic market."""
    return inverse_panel()


def offline():
    data, orders = fixture()
    book = backtest_inverse(
        data, orders, STRADDLE, WEEKS.costs, WEEKS.funding, usd=False, liquidate=True
    )
    daily = book.hourly.nav.copy()
    daily.insert(0, "SIM", data.spot_data.index_price)
    return book, metrics(daily[daily.index.hour == 0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--fixture", action="store_true", help="Replay 60 synthetic weekly pairs")
    action.add_argument("--reference", action="store_true", help="Compare generated aggregates")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.reference:
        from .comparison import example_report
        example_report(args.output or Path("synthetic-output"))
        return
    book, stats = offline()
    book.check()
    if args.output:
        from .trace import instructions
        data, orders = fixture()
        args.output.mkdir(parents=True, exist_ok=True)
        instructions(orders, data.chain_ts, STRADDLE, "fixture").to_csv(args.output/"model.csv", index=False)
        book.positions.to_csv(args.output/"positions.csv", index=False)
        book.hourly.to_csv(args.output/"ledger.csv")
        book.rolls.to_csv(args.output/"rolls.csv", index=False)
        stats.to_csv(args.output/"stats.csv")
    print("Synthetic ATM pairs only. No historical data.")
    print(f"Balanced {len(book.hourly)} hours and {len(book.rolls)} rolls")
    print(stats.to_string())


if __name__ == "__main__":
    main()
