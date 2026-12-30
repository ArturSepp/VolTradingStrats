"""Independent clock, selection and signed coin accounting checks for lesson 6."""

import math
from pathlib import Path
import runpy
import shutil
import socket
import sys
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

import vol_trading_strats as vts
from examples import _risk_premium as risk
from examples import volatility_risk_premium as lesson

HOUR = pd.Timedelta(hours=1)
WEEK = 168 * HOUR
MAY = pd.Timestamp("2024-05-03 08:00", tz="UTC")
FLOWS = ["option", "entry_vs_mark", "option_fee", "perp", "execution", "hedge_fee", "funding"]


@pytest.fixture(scope="module")
def study():
    data = risk.market()
    with patch.object(lesson, "market", return_value=data), patch.object(
        vts, "backtest_inverse", wraps=vts.backtest_inverse
    ) as replay:
        rolls, totals = lesson.calculate()
    return data, replay.call_args_list, rolls, totals


def test_decisions_match_generic_tickets_and_source_quotes(study):
    data, calls, rolls, _ = study
    panel = risk.decision_panel(data)
    other = vts.multi_leg(
        panel, legs=[vts.Leg("P", -1, atm=True), vts.Leg("C", -1, atm=True)],
        max_entry_dte=7, exit_dte=0,
    )
    orders, weights = vts.inverse_orders(panel, other.model_portfolio)
    pd.testing.assert_frame_equal(calls[0].args[1], orders, check_exact=True)
    assert weights == {"leg1": -1.0, "leg2": -1.0}
    assert len(orders) == 59
    raw = data.chain_ts.set_index(["exchange_time", "contract"])
    for row in rolls.loc[rolls.scenario == "3.5 bp"].itertuples():
        assert row.entry.day_of_week == 4 and row.entry.hour == 8
        assert row.expiry == row.entry + WEEK
        for side, right in [("put", "P"), ("call", "C")]:
            contract = getattr(row, side)
            q = raw.loc[(row.entry, contract)]
            assert contract == f"SIM-{row.expiry:%Y%m%d}-{row.strike:.8g}-{right}"
            assert q.optiontype == right and q.source_time == row.entry and q.expiry == row.expiry
            assert row.strike == q.strike == data.spot_data.index_price.at[row.entry]
            assert getattr(row, side + "_delta") == q.delta
            assert getattr(row, side + "_iv") == q.pricing_iv == 0.55


def test_every_window_includes_settlement_and_uses_iv_less_realised(study):
    data, _, rolls, _ = study
    spot = data.spot_data.index_price
    start = pd.Timestamp("2024-01-12 08:00", tz="UTC")
    dates = pd.date_range(start, periods=59, freq="7D")
    reference = []
    for entry in dates:
        prices = [spot.at[entry + i * HOUR] for i in range(169)]
        returns = [math.log(b / a) for a, b in zip(prices[:-1], prices[1:], strict=True)]
        mean = math.fsum(returns) / 168
        reference.append(math.sqrt(8760 * math.fsum((r - mean) ** 2 for r in returns) / 167))
    for _, book in rolls.groupby("scenario"):
        assert book.entry.tolist() == dates.tolist()
        assert book.expiry.tolist() == (dates + WEEK).tolist()
        assert book.entry_iv.eq(0.55).all()
        np.testing.assert_allclose(book.realised_vol, reference, rtol=0, atol=1e-13)
        np.testing.assert_allclose(book.spread, 0.55 - np.array(reference), rtol=0, atol=1e-13)
    may = rolls.loc[(rolls.entry == MAY) & (rolls.scenario == "3.5 bp")].iloc[0]
    assert may.realised_vol == pytest.approx(0.5440896369261728, abs=1e-13)
    assert may.return_coin == pytest.approx(-0.007073855761542267, abs=1e-13)


def test_fee_cases_reuse_orders_and_count_unrounded_losses(study):
    data, calls, rolls, totals = study
    assert len(calls) == 4 and len(rolls) == 236
    assert totals.index.tolist() == ["Zero explicit fees", "1.5 bp", "3.5 bp", "5 bp"]
    assert totals.weeks.tolist() == [59] * 4
    assert totals.positive.tolist() == [26] * 4
    assert totals.losses.tolist() == [5, 10, 17, 20]
    for call, rate in zip(calls, (0, 0.00015, 0.00035, 0.00050), strict=True):
        assert call.args[0] is data and call.args[1] is calls[0].args[1]
        assert call.kwargs == dict(
            books={"Short Straddle": {"leg1": -1.0, "leg2": -1.0}},
            funding=vts.Funding.TARGET, usd=False, liquidate=True,
            costs=vts.Costs(
                vts.Price.MARK, vts.Price.MID, 0.0, rate,
                underlying_rate=0.0003 if rate else 0.0,
                delivery_rate=0.00015 if rate else 0.0,
                premium_cap=0.125 if rate else None,
            ),
        )
    for name, book in rolls.groupby("scenario"):
        np.testing.assert_allclose(book.net_coin, book[FLOWS].sum(axis=1), rtol=0, atol=1e-13)
        np.testing.assert_allclose(book.return_coin, book.net_coin / book.start_nav, rtol=0, atol=1e-13)
        assert math.prod(1 + r for r in book.return_coin) == pytest.approx(
            totals.at[name, "terminal_nav"], abs=1e-12
        )
    tiny = rolls.iloc[:3].copy()
    tiny["entry_iv"] = 0.55
    tiny["realised_vol"] = [0.55, 0.55 - 1e-12, 0.55 - 1e-12]
    tiny["start_nav"] = 1.0
    tiny["end_nav"] = [0.9, 1.0, 1.0 - 1e-12]
    counts = lesson.summarise(tiny).iloc[0]
    assert counts.positive == 2 and counts.losses == 1


def test_raw_coin_flows_include_carry_boundaries_and_last_liquidation(study):
    """Rebuild the 3.5 bp path in time order, without engine pricing or cost helpers."""
    data, _, rolls, _ = study
    quotes = {(q.exchange_time, q.contract): q for q in data.chain_ts.itertuples()}
    spot = data.spot_data
    nav, hedge = 1.0, 0.0
    for row in rolls.loc[rolls.scenario == "3.5 bp"].itertuples():
        assert row.start_nav == pytest.approx(nav, abs=1e-12)
        pnl = dict.fromkeys(FLOWS, 0.0)
        final = spot.index_price.at[row.expiry]
        for contract in (row.put, row.call):
            q = quotes[row.entry, contract]
            sign = 1 if q.optiontype == "C" else -1
            payout = max(0.0, sign * (final - q.strike)) / final
            pnl["option"] += nav * (q.mark_price - payout)
            mid = (q.bid_price + q.ask_price) / 2
            pnl["option_fee"] -= nav * (min(0.0003, mid / 8) + min(0.00015, payout / 8))

        for t, price in spot.loc[row.entry:row.expiry].iterrows():
            if t > row.entry:
                previous = spot.mark_price.at[t - HOUR]
                pnl["perp"] += hedge * (1 - previous / price.mark_price)
            target = 0.0
            if t < row.expiry:
                for contract in (row.put, row.call):
                    q = quotes[t, contract]
                    target += nav * (q.delta - q.mark_price) * q.underlying_price / price.mark_price
            if t > row.entry:
                pnl["funding"] -= target * price.fund
            # At a shared boundary the next roll trades from the carried hedge.
            if t < row.expiry or t == spot.index[-1]:
                change = target - hedge
                pnl["execution"] += change * (price.mark_price - price.last_price) / price.last_price
                pnl["hedge_fee"] -= abs(change) * 0.00035
                hedge = target
        for name, value in pnl.items():
            assert getattr(row, name) == pytest.approx(value, abs=1e-12)
        nav += math.fsum(pnl.values())
        assert row.end_nav == pytest.approx(nav, abs=1e-12)
    assert hedge == 0.0
    assert nav == pytest.approx(0.8050709804020235, abs=1e-12)


def test_missing_hour_moved_terminal_and_nonpositive_index(study):
    data, calls, rolls, _ = study
    orders = calls[0].args[1]
    spot = data.spot_data.index_price
    moved = spot.rename(index={spot.index[-1]: spot.index[-1] + HOUR})
    for invalid in (spot.drop(spot.index[175]), moved):
        with pytest.raises(ValueError, match="continuous hourly"):
            risk.realised_vol(invalid, orders)
    with pytest.raises(ValueError, match="positive"):
        risk.realised_vol(spot.mask(spot.index == MAY, 0.0), orders)
    with pytest.raises(ValueError, match="every weekly"):
        risk.realised_vol(spot, orders.iloc[:-1])
    bumped = spot.copy()
    bumped.iloc[-1] *= 1.1
    original = rolls.realised_vol.iloc[:59].to_numpy()
    updated = risk.realised_vol(bumped, orders)
    np.testing.assert_array_equal(updated[:-1], original[:-1])
    assert updated[-1] > original[-1]


def test_incomplete_stale_duplicate_and_mixed_expiry_quotes(study):
    data, _, _, _ = study
    quotes = data.chain_ts
    idx = quotes.index[quotes.exchange_time == MAY][0]
    for field, value, message in (
        ("source_time", MAY - HOUR, "fresh"),
        ("source_time", MAY + HOUR, "fresh"),
        ("expiry", MAY + WEEK + HOUR, "weekly expiry"),
    ):
        changed = quotes.copy()
        changed.loc[idx, field] = value
        with patch.object(data, "chain_ts", changed), pytest.raises(ValueError, match=message):
            risk.decision_panel(data)
    duplicate = pd.concat([quotes, quotes.loc[[idx]]], ignore_index=True)
    for bad, message in [(duplicate, "Duplicate"), (quotes.drop(idx), "complete strike")]:
        with patch.object(data, "chain_ts", bad), pytest.raises(ValueError, match=message):
            risk.decision_panel(data)


def test_post_entry_shock_changes_outcome_but_not_tickets(study):
    data, calls, rolls, _ = study
    spot = data.spot_data.copy()
    spot.loc[MAY + HOUR, ["index_price", "mark_price", "last_price"]] *= 1.05
    quotes = data.chain_ts.copy()
    quotes.loc[quotes.exchange_time == MAY + HOUR, "delta"] += 0.1
    with patch.object(data, "spot_data", spot), patch.object(data, "chain_ts", quotes):
        orders, legs, entry = lesson.select(data)
        pd.testing.assert_frame_equal(orders, calls[0].args[1], check_exact=True)
        assert entry.entry_iv.eq(0.55).all()
        changed = risk.realised_vol(spot.index_price, orders)
        book = vts.backtest_inverse(data, orders, **calls[2].kwargs)
    assert legs == calls[2].kwargs["books"]["Short Straddle"]
    original = rolls.loc[rolls.scenario == "3.5 bp"].reset_index(drop=True)
    i = original.index[original.entry == MAY][0]
    assert changed[i] > original.realised_vol.iat[i]
    assert book.rolls.start_nav.iat[i] == original.start_nav.iat[i]
    assert book.rolls.end_nav.iat[i] != original.end_nav.iat[i]


def test_isolated_offline_import_and_direct_dispatch(tmp_path, monkeypatch, capsys):
    for module in (risk, lesson):
        shutil.copyfile(module.__file__, tmp_path / Path(module.__file__).name)
    script = tmp_path / "volatility_risk_premium.py"
    initial = set(tmp_path.iterdir())

    def deny(*args, **kwargs):
        raise AssertionError("Unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    monkeypatch.setattr(socket.socket, "sendto", deny)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "_risk_premium", raising=False)
    try:
        namespace = runpy.run_path(str(script))
        assert list(namespace["Locals"]) == [namespace["Locals"].VOLATILITY_SPREAD]
        assert Path(sys.modules["_risk_premium"].__file__).parent == tmp_path
        assert capsys.readouterr() == ("", "")
        runpy.run_path(str(script), run_name="__main__")
        output = capsys.readouterr().out
        assert "2024-05-03 08:00 to 2024-05-10 08:00 UTC" in output
        assert "spread +0.591 volatility points" in output and "return -0.7074%" in output
        assert all(flow in output for flow in FLOWS)
        assert set(tmp_path.iterdir()) == initial
    finally:
        sys.modules.pop("_risk_premium", None)
