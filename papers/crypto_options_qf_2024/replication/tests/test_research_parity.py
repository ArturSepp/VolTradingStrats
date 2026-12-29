"""Reconcile the study's synthetic clock and cash flows independently."""

import math
from pathlib import Path

import numpy as np
import pandas as pd

from papers.crypto_options_qf_2024.replication import comparison, run
from vol_trading_strats.backtest.inverse import FLOWS


def test_synthetic_hedged_rolls(tmp_path: Path) -> None:
    """Check coin NAV and split the shared expiry hour between old and new rolls."""
    assert Path(run.__file__).samefile(Path(__file__).parents[1] / "run.py")

    book, stats = run.offline()
    x = book.hourly
    (name,) = x.nav.columns
    rows = book.rolls
    assert len(rows) == 60 and len(x) == 10081
    assert rows.series.eq(name).all()
    clock = pd.date_range(rows.entry.iloc[0], rows.expiry.iloc[-1], freq="h")
    assert x.index.as_unit("ns").equals(clock.as_unit("ns"))
    assert str(x.index.tz) == "UTC"
    assert (rows.expiry - rows.entry).eq(pd.Timedelta(days=7)).all()
    assert list(rows.expiry.iloc[:-1]) == list(rows.entry.iloc[1:])
    tickets = book.positions
    assert len(tickets) == 120
    assert tickets.quantity.lt(0).all()
    assert tickets.source_time.eq(tickets.entry).all()
    assert not tickets.duplicated(["entry", "series", "contract"]).any()
    assert set(zip(tickets.entry, tickets.expiry, strict=True)) == set(
        zip(rows.entry, rows.expiry, strict=True)
    )

    # Accruals settle through expiry. New fills and net hedge costs post at entry.
    cash = x.xs(name, axis=1, level=1)
    changes = cash[list(FLOWS)].sum(axis=1)
    np.testing.assert_allclose(1 + changes.cumsum(), cash.nav, atol=1e-12, rtol=0)
    np.testing.assert_allclose(cash.opening, cash.nav.shift(fill_value=1), atol=1e-12, rtol=0)
    assert cash.hedge.iloc[-1] == 0
    fees = tickets.groupby("entry").fee.sum()
    start = 1.0
    for row in rows.itertuples():
        active = cash.loc[row.entry:row.expiry]
        assert len(active) == 169
        accruals = active.iloc[1:]
        trades = active if row.expiry == cash.index[-1] else active.iloc[:-1]
        totals = {}
        for field in FLOWS:
            if field == "option_fee":
                delivery = active.option_fee.iloc[-1] - fees.get(row.expiry, 0)
                amount = fees[row.entry] + delivery
            else:
                window = accruals if field in {"option", "perp", "funding"} else trades
                amount = math.fsum(window[field])
            totals[field] = amount
            np.testing.assert_allclose(amount, getattr(row, field), atol=1e-12, rtol=0)
        np.testing.assert_allclose(row.start_nav, start, atol=1e-12, rtol=0)
        start += math.fsum(totals.values())
        np.testing.assert_allclose(start, row.end_nav, atol=1e-12, rtol=0)
    np.testing.assert_allclose(start, cash.nav.iloc[-1], atol=1e-12, rtol=0)

    comparison.example_report(tmp_path)
    cells = pd.read_csv(tmp_path / "synthetic_comparison.csv")
    assert len(cells) == 18 and cells.printed_match.all()
    assert not cells.duplicated(["table", "coin", "series", "metric"]).any()
    expected = comparison.read_bundle(comparison.EXAMPLE)["archive_check.csv"].loc[3, "SIM"]
    pd.testing.assert_frame_equal(
        stats.rename_axis("series"),
        expected,
        atol=1e-10,
        rtol=1e-10,
    )
