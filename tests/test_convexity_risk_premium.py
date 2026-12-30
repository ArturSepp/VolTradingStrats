"""Check the signed volatility butterfly independently of the lesson's construction."""

import math
from pathlib import Path
import runpy
import shutil
import socket
import sys
from unittest.mock import patch

import numpy as np
from option_chain_analytics import OptionsDataDFs
import pandas as pd
import pytest

import vol_trading_strats as vts
from examples import _risk_premium as risk
from examples import convexity_risk_premium as lesson

HOUR = pd.Timedelta(hours=1)
WEEK = 168 * HOUR
FLOWS = ["option", "entry_vs_mark", "option_fee", "perp", "execution", "hedge_fee", "funding"]
RATES = {"Zero explicit fees": 0.0, "1.5 bp": 0.00015, "3.5 bp": 0.00035, "5 bp": 0.00050}
SIZES = {"leg1": 1, "leg2": -1, "leg3": -1, "leg4": 1}
SIDES = ("put", "atm_put", "atm_call", "call")


def close(actual, expected):
    np.testing.assert_allclose(actual, expected, atol=1e-12, rtol=0, equal_nan=False)


@pytest.fixture(scope="module")
def study():
    base = risk.market()
    accounts, reference = [], []
    backtest = vts.backtest_inverse

    def observe(data, orders, **kwargs):
        ledger = backtest(data, orders, **kwargs)
        capture = accounts if len(kwargs["books"]) == 1 else reference
        capture.append((data, orders, kwargs, ledger))
        return ledger

    with patch.object(lesson, "market", return_value=base), patch.object(vts, "backtest_inverse", observe):
        rolls, totals, comparison = lesson.calculate()
    return base, accounts, reference, rolls, totals, comparison


def test_repriced_wings_use_original_clock_and_scalar_black(study):
    base, accounts = study[:2]
    pd.testing.assert_frame_equal(accounts[0][0].chain_ts, base.chain_ts, check_exact=True)
    lifted = accounts[4][0]
    pd.testing.assert_frame_equal(lifted.spot_data, base.spot_data, check_exact=True)
    quotes = lifted.chain_ts
    common = ["contract", "strike", "optiontype", "underlying_price", "source_time", "exchange_time", "expiry"]
    pd.testing.assert_frame_equal(quotes[common], base.chain_ts[common], check_exact=True)
    assert len(quotes) == 100800 and quotes.groupby("contract").pricing_iv.nunique().eq(1).all()
    k0 = base.spot_data.index_price.reindex(quotes.expiry - WEEK).to_numpy()
    close(quotes.pricing_iv, 0.55 + 0.02 * ((quotes.strike - k0) / (0.05 * k0)) ** 2)
    close(quotes.bid_price, 0.96 * quotes.mark_price)
    close(quotes.ask_price, 1.02 * quotes.mark_price)

    def cdf(x):
        return 0.5 * math.erfc(-x / math.sqrt(2))

    week = quotes.loc[quotes.expiry == quotes.expiry.min()]
    assert len(week) == 1680
    for q in week.itertuples():
        sign = 1 if q.optiontype == "C" else -1
        k = q.strike / q.underlying_price
        std = q.pricing_iv * math.sqrt((q.expiry - q.exchange_time) / HOUR / 8760)
        d1 = -math.log(k) / std + std / 2
        delta = sign * cdf(sign * d1)
        assert abs(delta - q.delta) < 1e-12
        assert abs(delta - sign * k * cdf(sign * (d1 - std)) - q.mark_price) < 1e-12


def components(panel):
    parts = []
    for preset, sign in ((vts.long_strangles, 1), (vts.short_straddles, -1)):
        plan = preset(panel, max_entry_dte=7, exit_dte=0)
        pair, sizes = vts.inverse_orders(panel, plan.model_portfolio)
        assert sizes == {"leg1": sign, "leg2": sign}
        parts.append(pair)
    return parts


def test_four_tickets_match_independent_strangle_and_straddle(study):
    _, accounts, _, rolls, _, _ = study
    for i, smile in enumerate(("Flat", "Rich wings")):
        data, orders, kwargs, _ = accounts[i * 4]
        panel = risk.decision_panel(data)
        wings, body = components(panel)
        assert kwargs["books"] == {"Vol butterfly": SIZES}
        assert orders.entry.tolist() == data.spot_data.index[168:-1:168].tolist()
        assert orders.expiry.tolist() == data.spot_data.index[336::168].tolist()
        assert orders.equals(accounts[0][1])
        actual = rolls.loc[(rolls.smile == smile) & (rolls.scenario == "3.5 bp")]
        for pair in (wings, body):
            assert pair[["entry", "expiry"]].equals(orders[["entry", "expiry"]])
        raw = panel.chain_ts.set_index(["exchange_time", "contract"])
        for leg, name, right, expected in zip(SIZES, SIDES, "PPCC", (wings.leg1, body.leg1, body.leg2, wings.leg2)):
            assert orders[leg].equals(expected)
            assert actual[name].tolist() == expected.tolist()
            assert actual[name + "_weight"].eq(SIZES[leg]).all()
            q = raw.loc[list(zip(orders.entry, expected))]
            assert q.optiontype.eq(right).all()
            assert q.source_time.tolist() == orders.entry.tolist()
            assert q.expiry.tolist() == orders.expiry.tolist()
            fields = {"strike": "strike", "delta": "delta", "iv": "pricing_iv", "mark": "mark_price"}
            for field, column in fields.items():
                assert actual[name + "_" + field].tolist() == q[column].tolist()


def test_symmetric_lift_increases_debit_and_preserves_rr(study):
    base, _, _, rolls, _, _ = study
    flat, rich = [rolls.loc[rolls.smile == s].reset_index(drop=True) for s in ("Flat", "Rich wings")]
    assert len(flat) == len(rich) == 236
    assert flat[["entry", "expiry", *SIDES]].equals(rich[["entry", "expiry", *SIDES]])
    for rows, lift in ((flat, 0), (rich, 0.02)):
        k = base.spot_data.index_price.reindex(rows.entry).to_numpy()
        close(rows.put_strike, 0.95 * k)
        close(rows.call_strike, 1.05 * k)
        assert rows.atm_put_strike.eq(rows.atm_call_strike).all() and rows.atm_put_strike.eq(k).all()
        assert rows.put_delta.between(-0.30, -0.20).all() and rows.call_delta.between(0.20, 0.30).all()
        close(rows.atm_iv, 0.55)
        close(rows.put_iv, 0.55 + lift)
        close(rows.call_iv, 0.55 + lift)
        close(rows.bf, (rows.put_iv + rows.call_iv - rows.atm_put_iv - rows.atm_call_iv) / 2)
        close(rows.bf, lift)
        close(rows.rr, rows.call_iv - rows.put_iv)
        close(rows.rr, 0.0)
        close(rows.premium, rows.put_mark + rows.call_mark - rows.atm_put_mark - rows.atm_call_mark)
    assert (rich.premium > flat.premium).all()
    close(rich.atm_call_mark, flat.atm_call_mark)
    close(rich.atm_put_mark, flat.atm_put_mark)
    close(rich.intrinsic, flat.intrinsic)


def test_intrinsic_at_and_between_every_strike(study):
    for data, orders, _, _ in study[1][::4]:
        panel = risk.decision_panel(data)
        wings, body = components(panel)
        raw = panel.chain_ts.set_index(["exchange_time", "contract"]).strike
        for w, b in zip(wings.itertuples(), body.itertuples(), strict=True):
            low, high = raw.at[w.entry, w.leg1], raw.at[w.entry, w.leg2]
            mid = raw.at[b.entry, b.leg1]
            assert low < mid < high and mid == raw.at[b.entry, b.leg2]
            spot = np.array([low * 0.8, low, (low + mid) / 2, mid, (mid + high) / 2, high, 1.2 * high])
            strangle = np.maximum(low - spot, 0) + np.maximum(spot - high, 0)
            straddle = -np.maximum(mid - spot, 0) - np.maximum(spot - mid, 0)
            close(lesson.settlement(spot, low, mid, high), (strangle + straddle) / spot)
            assert lesson.settlement(mid, low, mid, high) == 0
        assert len(orders) == 59


def test_shuffled_prefix_and_tied_wings(study):
    data, orders = study[1][4][:2]
    panel = risk.decision_panel(data)
    end = orders.entry.iat[11]
    q = panel.chain_ts.loc[panel.chain_ts.exchange_time <= end].sample(frac=1, random_state=4)
    prefix = OptionsDataDFs(chain_ts=q, spot_data=panel.spot_data.loc[:end + WEEK], ticker="SIM")
    got, weights, _ = lesson.select(prefix)
    assert weights == SIZES
    pd.testing.assert_frame_equal(got, orders.iloc[:12], check_exact=True)
    t = orders.entry.iat[0]
    calls = q.loc[(q.exchange_time == t) & (q.optiontype == "C")].nlargest(2, "strike")
    a, b = calls.sort_values("contract").index
    for ask, winner in ((0.011, b), (0.010, a)):
        tied = q.copy()
        tied.loc[[a, b], ["delta", "bid_price", "ask_price"]] = [0.25, 0.009, 0.010]
        tied.at[a, "ask_price"] = ask
        with patch.object(prefix, "chain_ts", tied):
            assert lesson.select(prefix)[0].leg4.iat[0] == tied.at[winner, "contract"]


def test_reject_missing_future_inverted_and_split_legs(study):
    data, orders = study[1][0][:2]
    panel = risk.decision_panel(data)
    t = orders.entry.iat[0]
    q = panel.chain_ts.copy()
    wing = q.contract == orders.leg1.iat[0]
    duplicate = pd.concat([q, q.loc[wing]], ignore_index=True)
    with patch.object(panel, "chain_ts", duplicate), pytest.raises(ValueError, match="Duplicate contract"):
        lesson.entry_quotes(panel, orders, SIZES)
    with patch.object(panel, "chain_ts", q.loc[~wing]), pytest.raises(ValueError, match="entry quote"):
        lesson.entry_quotes(panel, orders, SIZES)
    for field, value in (("source_time", t + HOUR), ("expiry", t + WEEK + HOUR)):
        bad = q.copy()
        bad.loc[wing, field] = value
        with patch.object(panel, "chain_ts", bad), pytest.raises(ValueError, match="entry quote"):
            lesson.entry_quotes(panel, orders, SIZES)
    for contract, message in ((orders.leg2.iat[0], "central strike"), (orders.leg1.iat[0], "opposite sides")):
        bad = q.copy()
        bad.loc[bad.contract == contract, "strike"] *= 1.1
        with patch.object(panel, "chain_ts", bad), pytest.raises(ValueError, match=message):
            lesson.entry_quotes(panel, orders, SIZES)


def test_reject_sign_flip_and_duplicate_settlement(study):
    data, orders, _, ledger = study[1][0]
    panel = risk.decision_panel(data)
    with pytest.raises(ValueError, match="long wings"):
        lesson.entry_quotes(panel, orders, dict(SIZES, leg2=1))
    entry = lesson.entry_quotes(panel, orders, SIZES)
    bad = ledger.rolls.copy()
    spot = data.spot_data.index_price.at[orders.expiry.iat[0]]
    first = entry.iloc[0]
    payout = lesson.settlement(spot, first.put_strike, first.atm_put_strike, first.call_strike)
    assert payout != 0
    bad.at[0, "option"] += payout
    with pytest.raises(ArithmeticError, match="one settlement"):
        lesson.attribute(data, bad, entry)


def test_net_hedge_turnover_fees_and_one_settlement_per_roll(study):
    """Rebuild the four inventories before sizing the combined hourly hedge trade."""
    _, accounts, _, rolls, totals, _ = study
    assert len(rolls) == 472 and len(totals) == len(accounts) == 8
    assert totals.index.tolist() == [(s, f) for s in ("Flat", "Rich wings") for f in RATES]
    for i, ((smile, label), total) in enumerate(totals.iterrows()):
        data, orders, kwargs, ledger = accounts[i]
        rate = RATES[label]
        assert orders is accounts[i - i % 4][1]
        assert kwargs["books"] == {"Vol butterfly": SIZES}
        assert kwargs["funding"] == vts.Funding.TARGET and kwargs["liquidate"] and not kwargs["usd"]
        assert kwargs["costs"] == vts.Costs(
            vts.Price.MARK, vts.Price.MID, 0.0, rate, underlying_rate=0.0003 if rate else 0.0,
            delivery_rate=0.00015 if rate else 0.0, premium_cap=0.125 if rate else None,
        )
        book = rolls.loc[(rolls.smile == smile) & (rolls.scenario == label)]
        assert total.weeks == len(book) == 59
        assert book.entry.iloc[1:].tolist() == book.expiry.iloc[:-1].tolist()
        nav = book.start_nav.to_numpy()
        close(nav, np.r_[1.0, book.end_nav.to_numpy()[:-1]])
        spot = data.spot_data.loc[book.entry.iat[0]:]
        mark = spot.mark_price.to_numpy()
        final = spot.index_price.to_numpy()[168::168]
        tickets = ledger.positions.set_index(["entry", "contract"])
        assert len(tickets) == 236 and tickets.index.is_unique
        hedges = []
        gross, debit, fees = np.zeros(59), np.zeros(59), np.zeros(59)
        for side, right, size in zip(SIDES, (-1, -1, 1, 1), (1, -1, -1, 1), strict=True):
            positions = tickets.loc[list(zip(book.entry, book[side]))]
            close(positions.quantity, size * nav)
            assert positions.expiry.tolist() == book.expiry.tolist()
            assert positions.source_time.tolist() == book.entry.tolist()
            q = data.chain_ts.loc[data.chain_ts.contract.isin(book[side])].sort_values("exchange_time")
            assert q.exchange_time.tolist() == spot.index[:-1].tolist()
            entry = q.iloc[::168]
            close(positions.fill, entry.mark_price)
            intrinsic = np.maximum(right * (final - entry.strike.to_numpy()), 0) / final
            gross += size * intrinsic
            debit += size * entry.mark_price.to_numpy()
            mid = (entry.bid_price.to_numpy() + entry.ask_price.to_numpy()) / 2
            if rate:
                fees -= nav * (np.minimum(0.0003, mid / 8) + np.minimum(0.00015, intrinsic / 8))
            target = np.repeat(size * nav, 168) * (q.mark_price - q.delta).to_numpy()
            hedges.append(np.r_[target * q.underlying_price.to_numpy() / mark[:-1], 0])
        close(book.intrinsic, gross)
        close(book.option, nav * (gross - debit))
        close(book.entry_vs_mark, 0)
        close(book.option_fee, fees)

        net = np.sum(hedges, axis=0)
        close(ledger.hourly.hedge["Vol butterfly"].loc[spot.index], net)
        held = net[:-1] * (1 - mark[:-1] / mark[1:])
        funding = -net[1:] * spot.fund.to_numpy()[1:]
        funding[167::168] = 0
        close(book.perp, held.reshape(59, 168).sum(axis=1))
        close(book.funding, funding.reshape(59, 168).sum(axis=1))
        # A change at a shared boundary belongs to the new roll. Close just the last hedge.
        trade = np.diff(net, prepend=0.0)
        starts = np.arange(0, len(mark) - 1, 168)
        volume = np.add.reduceat(abs(trade), starts)
        separate = sum(abs(np.diff(h, prepend=0.0)).sum() for h in hedges)
        assert volume.sum() < separate
        close(book.hedge_volume, volume)
        close(book.turnover, volume / nav)
        close(book.hedge_fee, -volume * rate)
        close(book.execution, np.add.reduceat(trade * (mark / spot.last_price.to_numpy() - 1), starts))
        close(book.net_coin, book[FLOWS].sum(axis=1))
        close(book.net_coin, book.end_nav - nav)
        close(book.return_coin, book.net_coin / nav)
        for key in [*FLOWS, "hedge_volume"]:
            close(total[key], math.fsum(book[key]))
        compound = math.prod(1 + r for r in book.return_coin)
        close(total.terminal_nav, compound)
        close(total.net_return, compound - 1)
        close(ledger.hourly.nav["Vol butterfly"].iat[-1], compound)


def test_same_clock_comparison_matches_independent_presets(study):
    _, accounts, reference, _, totals, comparison = study
    assert len(reference) == 1
    data, orders, kwargs, ledger = reference[0]
    assert data is accounts[2][0] and orders is accounts[2][1]
    assert kwargs["costs"] == accounts[2][2]["costs"]
    assert kwargs["funding"] == vts.Funding.TARGET and kwargs["liquidate"] and not kwargs["usd"]
    assert comparison.index.tolist() == ["Short straddle", "Risk reversal", "Vol butterfly"]
    assert comparison.scenario.eq("3.5 bp").all() and comparison.initial_nav.eq(1).all()
    assert comparison.weeks.eq(59).all() and comparison.entry.eq(orders.entry.iat[0]).all()
    assert comparison.expiry.eq(orders.expiry.iat[-1]).all()
    assert comparison[list(SIDES)].values.tolist() == [[0, -1, -1, 0], [-1, 0, 0, 1], [1, -1, -1, 1]]
    panel = risk.decision_panel(data)
    for name, preset in (("Short straddle", vts.short_straddles), ("Risk reversal", vts.risk_reversals)):
        plan = preset(panel, max_entry_dte=7, exit_dte=0)
        pair, weights = vts.inverse_orders(panel, plan.model_portfolio)
        for original, joint in zip(pair.itertuples(), orders.itertuples(), strict=True):
            expected = {getattr(original, k): v for k, v in weights.items()}
            assert expected == {getattr(joint, k): v for k, v in kwargs["books"][name].items()}
        positions = ledger.positions.loc[ledger.positions.series == name]
        assert len(positions) == 118
        close(comparison.at[name, "terminal_nav"], ledger.hourly.nav[name].iat[-1])
    close(comparison.at["Vol butterfly", "terminal_nav"], totals.loc[("Flat", "3.5 bp"), "terminal_nav"])
    close(comparison.net_return, comparison.terminal_nav - 1)


def test_isolated_offline_import_and_direct_dispatch(tmp_path, monkeypatch, capsys):
    for module in (risk, lesson):
        shutil.copyfile(module.__file__, tmp_path / Path(module.__file__).name)
    script = tmp_path / "convexity_risk_premium.py"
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
        assert list(namespace["Locals"]) == [namespace["Locals"].CONVEXITY]
        assert Path(sys.modules["_risk_premium"].__file__).parent == tmp_path
        assert capsys.readouterr() == ("", "")
        runpy.run_path(str(script), run_name="__main__")
        output = capsys.readouterr().out
        assert "2024-01-12 08:00 to 2024-01-19 08:00 UTC" in output
        assert "59 weeks" in output and "+2.000" in output
        assert all(text in output for text in ("Short straddle", "Risk reversal", "Vol butterfly"))
        assert "vega neutrality" in output
        assert set(tmp_path.iterdir()) == initial
    finally:
        sys.modules.pop("_risk_premium", None)
