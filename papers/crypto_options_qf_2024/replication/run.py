"""Reproduce Lucic and Sepp QF results from local data, or run an offline fixture."""

import argparse
from pathlib import Path

from vol_trading_strats.backtest.inverse import backtest_inverse
from vol_trading_strats.synthetic import inverse_panel

from . import oca_history
from .exhibits import EXHIBITS, OFFLINE, generate, nav_table
from .specs import OOS, STRADDLE, WEEKS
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


def archived_tables(inputs, exports, dest):
    result = nav_table(inputs, exports)
    dest.mkdir(exist_ok=True, parents=True)
    result.to_csv(dest / "tables.csv")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--exhibit", choices=EXHIBITS,
        help="Figures 1 and 2 run offline. Other exhibits need --inputs. Use a fresh --output.",
    )
    group.add_argument(
        "--reference", action="store_true", help="Compare synthetic reference aggregates offline"
    )
    parser.add_argument(
        "--inputs", type=Path, help="Licensed market.json with portable input roots"
    )
    group.add_argument("--fixture", action="store_true", help="Run an offline VolTradingStrats and QIS smoke test")
    group.add_argument(
        "--prepare", action="store_true", help="Project the local market files for the mark runs"
    )
    group.add_argument(
        "--study", choices=["archive", "tables", "marks", "weeks", "oos", "all"]
    )
    parser.add_argument(
        "--output", type=Path, help="Output directory outside the checkout. Use a fresh path for each exhibit."
    )
    parser.add_argument(
        "--reader", choices=oca_history.READERS,
        help=f"Deribit reader for the OOS study (default {oca_history.DEFAULT_READER})",
    )
    parser.add_argument(
        "--historical", action="store_true",
        help="Use the original reporting conventions for --exhibit figure-3 through figure-9.",
    )
    args = parser.parse_args()
    if args.historical and args.exhibit not in {f"figure-{n}" for n in range(3, 10)}:
        parser.error("--historical requires --exhibit figure-3 through figure-9")
    if args.reader is not None and args.study not in ("oos", "all"):
        parser.error("--reader requires --study oos or --study all")
    if args.exhibit:
        if not args.output:
            parser.error("--exhibit requires a fresh --output directory.")
        try:
            if args.historical:
                from .historical import generate_historical

                generate_historical(args.exhibit, args.inputs, args.output)
            else:
                generate(args.exhibit, args.inputs, args.output)
        except (OSError, KeyError, ValueError) as exc:
            parser.error(f"{exc}. {OFFLINE}")
        return
    if (
        (args.reference or args.fixture)
        and args.output
        and args.output.exists()
        and (not args.output.is_dir() or any(args.output.iterdir()))
    ):
        parser.error("Choose an empty --output directory to preserve previous results.")
    if args.reference:
        from .comparison import example_report

        if args.output:
            example_report(args.output)
        else:
            from tempfile import TemporaryDirectory

            with TemporaryDirectory() as temp:
                example_report(Path(temp))
        return
    if args.fixture:
        book, stats = offline()
        if args.output:
            from .trace import instructions

            data, orders = fixture()
            args.output.mkdir(parents=True, exist_ok=True)
            instructions(orders, data.chain_ts, STRADDLE, "fixture").to_csv(
                args.output / "model.csv", index=False
            )
            book.positions.to_csv(args.output / "positions.csv", index=False)
            book.hourly.to_csv(args.output / "ledger.csv")
            book.rolls.to_csv(args.output / "rolls.csv", index=False)
            stats.to_csv(args.output / "stats.csv")
        print("Synthetic ATM pairs only. No historical data.")
        print(f"Balanced {len(book.hourly)} hours and {len(book.rolls)} rolls")
        print(stats.to_string())
        return
    out = args.output or Path.cwd()
    from .validation import paths

    try:
        sources = paths("prepare" if args.prepare else args.study, out, args.inputs)
    except (OSError, KeyError, ValueError) as exc:
        parser.error(f"{exc}. {OFFLINE}")
    if args.output is None:
        parser.error("Supply --output for a historical study.")
    inputs = sources.get("marks")
    if args.study in ("archive", "tables", "all"):
        try:
            archived_tables(inputs, sources["archive"], out / "archive")
        except (OSError, KeyError, ValueError) as exc:
            parser.error(f"{exc}. {OFFLINE}")
        if args.study == "tables":
            return
    # Only historical runs need the optional data readers.
    from .archive import CASES, sensitivity
    from .inputs import prepare
    from .study import marks, weekly

    cache = sources["projection"]
    if args.prepare:
        for coin in ("BTC", "ETH"):
            try:
                prepare(coin, sources["raw"], inputs, cache)
            except (OSError, KeyError, ValueError) as exc:
                parser.error(f"{coin}_freq_H.feather or {coin}_inputs.csv.gz: {exc}. {OFFLINE}")
        return
    if args.study in ("archive", "all"):
        legacy = sources["archive"]
        for case in CASES:
            sensitivity(case, legacy, sources["raw"], inputs, out / "archive")
    for coin in ("BTC", "ETH"):
        if args.study in ("marks", "all"):
            marks(coin, cache, inputs, out / "marks")
        if args.study in ("weeks", "all"):
            marks(coin, cache, inputs, out / "weeks", completed=True)
        if args.study in ("oos", "all"):
            history = oca_history.reconstruct(
                coin, sources["oos"], reader=args.reader or oca_history.DEFAULT_READER
            )
            weekly(coin, *history, OOS, out / "oos" / coin)


if __name__ == "__main__":
    main()
