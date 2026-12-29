"""Independent quote, selection and accounting checks for the skew tutorial."""

import math
from pathlib import Path
import runpy
import shutil
import socket
import sys
from unittest.mock import patch

import numpy as np
import option_chain_analytics as oca
import pandas as pd
import pytest

import vol_trading_strats as vts
from examples import _risk_premium as risk
from examples import skew_risk_premium as lesson

HOUR = pd.Timedelta(hours=1)
DAY = 24 * HOUR
WEEK = 7 * DAY
FLOWS = ["option", "entry_vs_mark", "option_fee", "perp", "execution", "hedge_fee", "funding"]
RATES = {"Zero explicit fees": 0.0, "1.5 bp": 0.00015, "3.5 bp": 0.00035, "5 bp": 0.00050}
SMILES = {"Flat": 0.0, "Call rich": 0.02, "Put rich": -0.02}


def close(actual, expected, tol=1e-12):
    np.testing.assert_allclose(actual, expected, atol=tol, rtol=0, equal_nan=False)


@pytest.fixture(scope="module")
def study():
    base = risk.market()
    accounts = []
    backtest = vts.backtest_inverse

    def observe(data, orders, **kwargs):
        ledger = backtest(data, orders, **kwargs)
        accounts.append((data, orders, kwargs, ledger))
        return ledger

    with patch.object(lesson, "market", return_value=base), patch.object(vts, "backtest_inverse", observe):
        rolls, totals = lesson.trade_study()
    return base, accounts, rolls, totals


def test_minimum_tenor_exact_longer_and_absent():
    t = pd.Timestamp("2026-01-05 21:00", tz="UTC")
    times = [t, t + DAY, t + 10 * DAY]
    expiries = [t + WEEK, t + 15 * DAY]
    data = oca.generate_simulated_options_history(value_times=times, expiries=expiries)
    chains = oca.create_chain_timeseries(options_data=data, dates_schedule=times, time_selection="exact")
    with patch.object(oca, "compute_atm_vol_skew_timeseries", wraps=oca.compute_atm_vol_skew_timeseries) as query:
        short, long = [lesson.rolled_quotes(chains, days) for days in (7, 14)]
    assert [c.kwargs["days_before_roll"] for c in query.call_args_list] == [7, 14]
    for frame, first in ((short, 7), (long, 15)):
        assert frame.index.tolist() == frame.observation_time.tolist() == times
        assert frame.dte.iloc[:2].tolist() == [first, 14]
        assert frame.expiry.iloc[:2].tolist() == [t + first * DAY, expiries[1]]
        fields = ["expiry", "expiry_id", "dte", "call", "put", "rr", "slope"]
        assert frame.loc[times[-1], fields].isna().all()
    with pytest.raises(ValueError, match="scheduled"):
        lesson.rolled_quotes({t: chains[t + DAY]}, 7)


def test_oca_slope_uses_selected_raw_iv_and_actual_maturity():
    history = lesson.chain_study()
    raw = oca.generate_simulated_options_history().chain_ts
    assert history.groupby("minimum_days").size().to_dict() == {7: 42, 14: 42}
    for row in history.itertuples():
        assert row.value_time == row.observation_time
        eligible = raw.loc[(raw.exchange_time == row.value_time)
                           & (raw.expiry >= row.value_time + row.minimum_days * DAY)]
        assert row.expiry == eligible.expiry.min() == row.value_time + row.dte * DAY
        quotes = eligible.loc[eligible.expiry == row.expiry].set_index("contract")
        call, put = quotes.loc[row.call], quotes.loc[row.put]
        for q, right, side in ((call, "C", "call"), (put, "P", "put")):
            assert q.optiontype == right and q.mat_id == row.expiry_id
            assert getattr(row, side + "_iv") == q.mark_iv
            assert getattr(row, side + "_strike") == q.strike
            assert getattr(row, side + "_delta") == q.delta
            candidates = quotes.loc[quotes.optiontype == right, "delta"].abs()
            assert abs(abs(q.delta) - 0.25) == (candidates - 0.25).abs().min()
        rr = call.mark_iv - put.mark_iv
        close(row.rr, rr)
        close(row.slope, rr / (math.log(call.strike) - math.log(put.strike)))


def test_scalar_black_quotes_flat_control_and_opposite_tilts(study):
    base, accounts, _, _ = study

    def cdf(x):
        return math.erfc(-x / math.sqrt(2)) / 2

    assert base.chain_ts.pricing_iv.eq(0.55).all()
    for i, tilt in enumerate(SMILES.values()):
        data = accounts[8 * i][0]
        q = data.chain_ts
        pd.testing.assert_frame_equal(data.spot_data, base.spot_data, check_exact=True)
        if not tilt:
            pd.testing.assert_frame_equal(q, base.chain_ts, check_exact=True)
        assert len(q) == 100800 and q.groupby("contract").pricing_iv.nunique().eq(1).all()
        centre = data.spot_data.index_price.reindex(q.expiry - WEEK).to_numpy()
        close(q.pricing_iv, 0.55 + tilt * (q.strike / centre - 1) / 0.05)
        close(q.bid_price, q.mark_price * 0.96)
        close(q.ask_price, q.mark_price * 1.02)
        week = q.loc[q.expiry == q.expiry.min()]
        assert len(week) == 1680
        for row in week.itertuples():
            sign = 1 if row.optiontype == "C" else -1
            k = row.strike / row.underlying_price
            std = row.pricing_iv * math.sqrt((row.expiry - row.exchange_time) / HOUR / 8760)
            d1 = -math.log(k) / std + std / 2
            delta = sign * cdf(sign * d1)
            assert abs(row.delta - delta) <= 1e-12
            assert abs(row.mark_price - (delta - sign * k * cdf(sign * (d1 - std)))) <= 1e-12


def test_grid_rejects_bad_prices_parity_and_curvature(study):
    base = study[0]
    q = base.chain_ts.loc[base.chain_ts.exchange_time == base.spot_data.index[0]].copy()
    atm = q.strike.eq(base.spot_data.index_price.iloc[0])
    with pytest.raises(ValueError, match="positive"):
        risk.controlled_smile(base, 0.6)
    with pytest.raises(ValueError, match="two-sided"):
        risk.check_smile(q.assign(ask_price=-1))
    with pytest.raises(ValueError, match="paired|matched"):
        risk.check_smile(q.iloc[1:])
    for mask, message in ((atm & q.optiontype.eq("C"), "parity"), (atm, "convex")):
        bad = q.copy()
        bad.loc[mask, ["bid_price", "mark_price", "ask_price"]] += 0.01
        with pytest.raises(ValueError, match=message):
            risk.check_smile(bad)


def best_pair(quotes):
    calls = [q for q in quotes if q.optiontype == "C" and 0.20 <= q.delta <= 0.30]
    puts = [q for q in quotes if q.optiontype == "P" and -0.30 <= q.delta <= -0.20]
    return min(
        (round(abs(c.delta - 0.25), 14), round(abs(p.delta + 0.25), 14),
         (c.ask_price - c.bid_price) + (p.ask_price - p.bid_price), c.contract, p.contract)
        for c in calls for p in puts if c.strike > p.strike and c.bid_price > 0 and p.bid_price > 0
    )[-2:]


def test_enumerated_pairs_generic_legs_and_preset(study):
    _, accounts, rolls, _ = study
    band = {"min": 0.20, "target": 0.25, "max": 0.30}
    for i, smile in enumerate(SMILES):
        panel = risk.decision_panel(accounts[8 * i][0])
        grouped = panel.chain_ts.groupby("exchange_time")
        for j, (direction, sign) in enumerate((("long", 1), ("short", -1))):
            data, orders, kwargs, _ = accounts[8 * i + 4 * j]
            build = vts.multi_leg(
                panel, legs=[vts.Leg("C", sign, delta=band), vts.Leg("P", -sign, delta=band)],
                max_entry_dte=7, exit_dte=0,
            )
            other, weights = vts.inverse_orders(panel, build.model_portfolio)
            pd.testing.assert_frame_equal(orders, other, check_exact=True)
            assert kwargs["books"]["Risk reversal"] == weights == {"leg1": sign, "leg2": -sign}
            assert orders.entry.tolist() == data.spot_data.index[168:-1:168].tolist()
            assert orders.expiry.tolist() == data.spot_data.index[336::168].tolist()
            observed = rolls.loc[(rolls.smile == smile) & (rolls.direction == direction)
                                 & (rolls.scenario == "Zero explicit fees")]
            for order, row in zip(orders.itertuples(), observed.itertuples(), strict=True):
                group = grouped.get_group(order.entry)
                assert best_pair(list(group.itertuples())) == (order.leg1, order.leg2) == (row.call, row.put)
                source = group.set_index("contract")
                for side, weight in (("call", sign), ("put", -sign)):
                    q = source.loc[getattr(row, side)]
                    assert q.exchange_time == q.source_time == row.entry == order.entry
                    assert q.expiry == row.expiry == order.expiry
                    assert getattr(row, side + "_weight") == weight
                    assert getattr(row, side + "_strike") == q.strike
                    assert getattr(row, side + "_delta") == q.delta
                    assert getattr(row, side + "_iv") == q.pricing_iv
                    assert getattr(row, side + "_mark") == q.mark_price


def test_matched_strikes_signed_rr_slope_and_premium(study):
    base, _, rolls, _ = study
    for smile, tilt in SMILES.items():
        subset = rolls.loc[rolls.smile == smile]
        assert len(subset) == 59 * 8
        k = base.spot_data.index_price.reindex(subset.entry).to_numpy()
        close(subset.atm_strike, k)
        close(subset.call_strike, 1.05 * k)
        close(subset.put_strike, 0.95 * k)
        close(subset.atm_iv, 0.55)
        close(subset.call_iv - subset.atm_iv, tilt)
        close(subset.put_iv - subset.atm_iv, -tilt)
        close(subset.call_minus_atm, tilt)
        close(subset.put_minus_atm, -tilt)
        close(subset.rr, 2 * tilt)
        close(subset.slope, (subset.call_iv - subset.put_iv) / (np.log(subset.call_strike)
                                                               - np.log(subset.put_strike)))
        sign = np.where(subset.direction == "long", 1, -1)
        close(subset.premium, sign * (subset.call_mark - subset.put_mark))
    assert rolls.groupby("entry")[["put", "call"]].nunique().eq(1).all().all()


def test_selection_invariant_to_order_prefix_and_delta_ties(study):
    _, accounts, _, _ = study
    data, orders = accounts[8][:2]
    panel = risk.decision_panel(data)
    q = panel.chain_ts
    end = orders.entry.iloc[18]
    part = q.loc[q.exchange_time <= end].sample(frac=1, random_state=7)
    prefix = oca.OptionsDataDFs(chain_ts=part, spot_data=panel.spot_data.loc[:end + WEEK], ticker="SIM")
    pd.testing.assert_frame_equal(lesson.select(prefix, "long")[0], orders.iloc[:19], check_exact=True)
    t = orders.entry.iloc[0]
    calls = part.loc[(part.exchange_time == t) & (part.optiontype == "C")].nlargest(2, "strike")
    i, j = calls.sort_values("contract").index
    for ask, winner in ((0.011, j), (0.010, i)):
        tied = part.copy()
        tied.loc[[i, j], ["delta", "bid_price", "ask_price"]] = [0.25, 0.009, 0.010]
        tied.at[i, "ask_price"] = ask
        with patch.object(prefix, "chain_ts", tied):
            tickets = lesson.select(prefix, "long")[0]
        assert tickets.leg1.iat[0] == tied.at[winner, "contract"]


def test_reject_missing_inverted_and_future_wings(study):
    _, accounts, _, _ = study
    data, orders = accounts[0][:2]
    q = data.chain_ts
    mask = (q.exchange_time == orders.entry.iat[0]) & (q.contract == orders.leg1.iat[0])
    future = q.copy()
    future.loc[mask, "source_time"] += HOUR
    for bad, reason in ((q.loc[~mask], "complete strike"), (future, "fresh")):
        with patch.object(data, "chain_ts", bad), pytest.raises(ValueError, match=reason):
            risk.decision_panel(data)
    panel = risk.decision_panel(data)
    for strike in (orders.leg1.iat[0], orders.leg2.iat[0]):
        changed = panel.chain_ts.copy()
        idx = changed.contract.eq(strike)
        changed.loc[idx, "delta"] = 0.50
        if strike == orders.leg2.iat[0]:
            changed.loc[idx, "delta"] = -0.25
            changed.loc[idx, "strike"] = 2 * changed.loc[idx, "strike"]
        with patch.object(panel, "chain_ts", changed), pytest.raises(ValueError, match="eligible"):
            lesson.select(panel, "long")


def test_reverse_trade_gross_flows_at_equal_size(study):
    _, _, rolls, _ = study
    for _, pair in rolls.groupby(["smile", "scenario"]):
        long, short = [pair.loc[pair.direction == side].reset_index(drop=True) for side in ("long", "short")]
        assert long.entry.equals(short.entry) and long.expiry.equals(short.expiry)
        for flow in ("option", "entry_vs_mark", "perp", "funding"):
            close(long[flow] / long.start_nav, -short[flow] / short.start_nav)
        close(long.option_fee / long.start_nav, short.option_fee / short.start_nav)
        # Later entries net a hedge sized at the previous roll's opening NAV.
        close(long.execution.iat[0], -short.execution.iat[0])
        close(long.hedge_fee.iat[0], short.hedge_fee.iat[0])
        assert (pair[["option_fee", "hedge_fee"]] <= 0).all().all()


def test_rebuild_hedges_cash_flows_and_compounding(study):
    _, accounts, rolls, totals = study
    assert len(rolls) == 1416 and len(totals) == len(accounts) == 24
    assert totals.index.tolist() == [(s, d, f) for s in SMILES for d in ("long", "short") for f in RATES]
    for i, (key, total) in enumerate(totals.iterrows()):
        data, orders, kwargs, ledger = accounts[i]
        smile, direction, label = key
        rate = RATES[label]
        assert orders is accounts[i - i % 4][1]
        assert kwargs["funding"] == vts.Funding.TARGET and kwargs["liquidate"] and not kwargs["usd"]
        assert kwargs["costs"] == vts.Costs(
            vts.Price.MARK, vts.Price.MID, 0.0, rate, underlying_rate=0.0003 if rate else 0.0,
            delivery_rate=0.00015 if rate else 0.0, premium_cap=0.125 if rate else None,
        )
        book = rolls.loc[(rolls.smile == smile) & (rolls.direction == direction) & (rolls.scenario == label)]
        assert total.weeks == len(book) == 59
        assert book.entry.iloc[1:].tolist() == book.expiry.iloc[:-1].tolist()
        nav = book.start_nav.to_numpy()
        close(nav, np.r_[1.0, book.end_nav.to_numpy()[:-1]])
        spot = data.spot_data.loc[book.entry.iat[0]:]
        mark = spot.mark_price.to_numpy()
        final = spot.index_price.to_numpy()[168::168]
        sign = 1 if direction == "long" else -1
        target = np.zeros(len(mark))
        option, fees = np.zeros(59), np.zeros(59)
        tickets = ledger.positions.set_index(["entry", "contract"])
        assert len(tickets) == 118 and tickets.index.is_unique
        for side, right in (("call", 1), ("put", -1)):
            qty = nav * sign * right
            positions = tickets.loc[list(zip(book.entry, book[side]))]
            close(positions.quantity, qty)
            assert positions.expiry.tolist() == book.expiry.tolist()
            assert positions.source_time.tolist() == book.entry.tolist()
            q = data.chain_ts.loc[data.chain_ts.contract.isin(book[side])].sort_values("exchange_time")
            assert q.exchange_time.tolist() == spot.index[:-1].tolist()
            entry = q.iloc[::168]
            close(positions.fill, entry.mark_price)
            intrinsic = np.maximum(right * (final - entry.strike.to_numpy()), 0) / final
            option += qty * (intrinsic - entry.mark_price.to_numpy())
            mid = (entry.bid_price.to_numpy() + entry.ask_price.to_numpy()) / 2
            if rate:
                fees -= nav * (np.minimum(0.0003, mid / 8) + np.minimum(0.00015, intrinsic / 8))
            target[:-1] += (np.repeat(qty, 168) * (q.mark_price - q.delta).to_numpy()
                            * q.underlying_price.to_numpy() / mark[:-1])
        close(book.option, option)
        close(book.entry_vs_mark, 0)
        close(book.option_fee, fees)
        close(ledger.hourly.hedge["Risk reversal"].loc[spot.index], target)
        held = target[:-1] * (1 - mark[:-1] / mark[1:])
        funding = -target[1:] * spot.fund.to_numpy()[1:]
        funding[167::168] = 0  # Old target flat at settlement. No opening accrual.
        close(book.perp, held.reshape(59, 168).sum(axis=1))
        close(book.funding, funding.reshape(59, 168).sum(axis=1))
        trade = np.diff(target, prepend=0.0)
        turnover = np.add.reduceat(abs(trade), np.arange(0, len(mark) - 1, 168))
        execution = trade * (mark / spot.last_price.to_numpy() - 1)
        close(book.execution, np.add.reduceat(execution, np.arange(0, len(mark) - 1, 168)))
        # The ledger reports turnover per opening coin. Fees use absolute trades.
        close(book.turnover, turnover / nav)
        close(book.hedge_fee, -turnover * rate)
        close(book.net_coin, book[FLOWS].sum(axis=1))
        close(book.net_coin, book.end_nav - nav)
        close(book.return_coin, book.net_coin / nav)
        compounded = math.prod(1 + r for r in book.return_coin)
        close(total.terminal_nav, compounded)
        close(total.net_return, compounded - 1)
        close(ledger.hourly.nav["Risk reversal"].iat[-1], compounded)


def test_isolated_offline_import_and_direct_dispatch(tmp_path, monkeypatch, capsys):
    for module in (risk, lesson):
        shutil.copyfile(module.__file__, tmp_path / Path(module.__file__).name)
    script = tmp_path / "skew_risk_premium.py"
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
        assert list(namespace["Locals"]) == [namespace["Locals"].SKEW]
        assert Path(sys.modules["_risk_premium"].__file__).parent == tmp_path
        assert capsys.readouterr() == ("", "")
        runpy.run_path(str(script), run_name="__main__")
        output = capsys.readouterr().out
        assert "2024-01-12 08:00 to 2024-01-19 08:00 UTC" in output
        assert "minimum 7d" in output and "minimum 14d" in output
        assert "+4.000" in output and "-4.000" in output
        assert output.count("Reverse") == 3 and "59 weeks" in output
        assert set(tmp_path.iterdir()) == initial
    finally:
        sys.modules.pop("_risk_premium", None)
