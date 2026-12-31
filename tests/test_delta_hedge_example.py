"""Check lesson 10 against independent cash flows on the original UTC observations."""

from dataclasses import replace
import math
import runpy
import shutil
import socket
import sys

import numpy as np
import pandas as pd
import pytest
import option_chain_analytics as oca
from option_chain_analytics.deribit_history import DeribitHistory

from examples import delta_hedge as lesson


CLOCK = pd.date_range("2024-01-12 03:00", periods=6, freq="h", tz="UTC")
CALL = "BTC-20240112-C-100"


def close(actual, expected):
    np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12, equal_nan=False)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("Unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    monkeypatch.setattr(socket.socket, "sendto", deny)


@pytest.fixture(scope="module")
def result():
    return lesson.calculate()


def reference(panel, quantity, dynamic, paid):
    """Match premium cash and inventory. Settle the prior USD face in coin."""
    quotes = panel.chain_ts.set_index("exchange_time")
    cash = 1.
    held = face = last_mark = 0.
    previous_price = panel.spot_data.mark_price.iloc[0]
    rows = []
    for i, (t, market) in enumerate(panel.spot_data.iterrows()):
        p = market.mark_price
        if i == 0:
            rows.append([0.] * 9 + [1.])
            continue
        row = quotes.loc[t]
        opening = i == 1
        expiry = t == row.expiry
        mark = row.mark_price
        option = 0. if opening else quantity * (mark - last_mark)
        # One inverse USD of prior notional pays 1/P_old - 1/P_new coins.
        hedge = face * (1 / previous_price - 1 / p) if not opening else 0.
        funding = -held * market.interest_1h if paid else 0.
        contracts = 0. if expiry else quantity
        exposure_usd = contracts * row.forward_price * (row.delta - mark) if contracts else 0.
        target = -exposure_usd / p if dynamic else 0.
        option_fee = abs(quantity) * mark * .005 if paid and opening else 0.
        hedge_fee = abs(target - held) * .00035 if paid else 0.
        premium_cash = -quantity * mark if opening else quantity * mark if expiry else 0.
        cash = math.fsum([cash, premium_cash, hedge, funding, -option_fee, -hedge_fee])
        nav = cash + contracts * mark
        net = math.fsum([option, hedge, funding, -option_fee, -hedge_fee])
        rows.append([held, target, option, hedge, funding, option_fee, hedge_fee, 0., net, nav])
        held, face, previous_price, last_mark = target, target * p, p, mark
    return pd.DataFrame(rows, index=panel.spot_data.index, columns=[
        "held", "hedge_units", "gross_option_pnl", "gross_hedge_pnl", "funding",
        "option_fee", "hedge_fee", "execution_pnl", "net", "nav",
    ])


def check_scenarios(study, panel):
    symbol = panel.chain_ts.contract.iloc[0]
    assert len(study.totals) == 8
    for side, q in (("long", 1.), ("short", -1.)):
        for policy in ("unhedged", "dynamic"):
            for cost in ("zero_cost", "paid"):
                key = side, policy, cost
                actual = study.hourly.loc[key]
                events = study.lots.loc[key]
                assert events.log_type_model.tolist() == ["add", "close"]
                assert events.trade_id.tolist() == ["call", "call"]
                assert events.contract.tolist() == [symbol, symbol]
                assert events.timestamp.tolist() == [CLOCK[1], CLOCK[-1]]
                assert events.status.eq("executed").all()
                close(events.allocated_size, [q, q])
                close(events.position_units, [q, q])
                close(events.fill_price, panel.chain_ts.sort_values("exchange_time").mark_price.iloc[[0, -1]])
                ref = reference(panel, q, policy == "dynamic", cost == "paid")
                assert list(actual.index) == list(ref.index) == list(CLOCK)
                close(actual[ref.columns], ref)
                assert actual.hedge_units.iloc[-1] == 0.
                fees = ref.option_fee + ref.hedge_fee
                close(actual.fees, fees)
                total = study.totals.loc[key]
                close(total.to_numpy(), [
                    math.fsum(ref.gross_option_pnl), math.fsum(ref.gross_hedge_pnl),
                    math.fsum(ref.funding), 0., math.fsum(fees), math.fsum(ref.net), ref.nav.iloc[-1],
                ])


def test_all_eight_replays_balance_every_hour(result):
    panel = lesson.simulated_panel()
    assert panel.chain_ts.contract.unique().tolist() == [CALL]
    # At zero carry the normalised ATM premium is 2 Phi(sigma sqrt(T) / 2) - 1.
    premium = math.erf(.60 * math.sqrt(4 / 8760) / math.sqrt(8))
    close(panel.chain_ts.mark_price.iloc[0], premium)
    close(panel.chain_ts.mark_price.iloc[-1], 1 / 101)
    check_scenarios(result, panel)


def test_linear_sign_and_wrong_inverse_hedge_fail(result):
    assert lesson.linear_sign_check() == (1., -1.)
    x = result.hourly.loc[("long", "dynamic", "zero_cost")]
    # Verify a USD 2 spot rise independently of the perpetual's USD 1.90 rise.
    first = x.iloc[2]
    assert first.gross_option_pnl > 0 > first.gross_hedge_pnl
    assert abs(first.net) > 1e-5
    held = -(x.delta.iloc[1] - x.premium.iloc[1]) * 100 / 100.2
    close(first.held, held)
    close(first.gross_hedge_pnl, held * (102.1 - 100.2) / 102.1)
    with pytest.raises(AssertionError):
        close(first.gross_hedge_pnl, -held * (102.1 - 100.2) / 102.1)


def test_direction_reverses_flows_but_not_costs(result):
    for policy in ("unhedged", "dynamic"):
        for costs in ("zero_cost", "paid"):
            buy = result.hourly.loc[("long", policy, costs)]
            sell = result.hourly.loc[("short", policy, costs)]
            signed = ["gross_option_pnl", "gross_hedge_pnl", "held", "hedge_units", "funding"]
            close(buy[signed], -sell[signed])
            close(buy.fees, sell.fees)
            close(buy.net + sell.net, -2 * buy.fees)
            if costs == "zero_cost":
                close(buy.fees, 0.)
                close(buy.funding, 0.)
            if policy == "unhedged":
                close(buy[["hedge_units", "funding", "hedge_fee"]], 0.)
    paid = result.hourly.loc[("long", "dynamic", "paid")]
    assert paid.funding.iloc[2] > 0 > paid.funding.iloc[3]
    assert paid.funding.iloc[-1] != 0 and paid.hedge_fee.iloc[-1] > 0
    close(paid.hedge_fee.iloc[-1], abs(paid.held.iloc[-1]) * .00035)
    with pytest.raises(AssertionError):
        close(paid.funding, -paid.hedge_units * paid.rate)


def observations():
    """Generated OCA packet with observed-format prices. No provider access."""
    panel = lesson.simulated_panel()
    chain = panel.chain_ts.assign(contract_size=.1)
    trace = chain[["exchange_time", "contract"]].assign(
        ticker="BTC", estimated=False, source_time=chain.exchange_time,
        forward_source=chain.exchange_time - pd.Timedelta(seconds=30),
    )
    units = dict(price="coin", index="USD", forward="USD", multiplier="forward",
                 contract_size={"BTC": .1}, interest_1h="decimal_interval_ending")
    header = dict(ticker="BTC", generation="generated", settings=dict(units=units))
    return DeribitHistory(chain, panel.spot_data, "BTC", trace, {"header": header})


@pytest.mark.parametrize("move", [0., 1., -1.], ids=["flat", "up", "down"])
def test_observed_paths_and_nonunit_forward_conversion(move):
    packet = observations()
    market, x = packet.spot_data, packet.chain_ts
    market["close"] = 100. + move * np.arange(len(CLOCK))
    market["mark_price"] = market.close + .75
    x["forward_price"] = x["usd_multiplier"] = x.exchange_time.map(market.close) + .25
    x["mark_price"] = [.04, .04 + .004 * move, .04 + .008 * move, .04 + .012 * move,
                       max(0., 5 * move) / market.close.iloc[-1]]
    x["delta"] = [.54, .58, .63, .49, np.nan]
    shuffled = replace(packet, chain_ts=x.iloc[::-1].copy())
    study = lesson.calculate(shuffled, contract=CALL)
    assert "generated" in study.source
    check_scenarios(study, packet)
    paid = study.hourly.loc[("long", "dynamic", "paid")]
    if move:
        assert (paid.gross_hedge_pnl.iloc[2:] * move < 0).all()
    else:
        close(paid.gross_hedge_pnl, 0.)
    assert paid.held.iloc[2] < 0


def test_future_prices_cannot_change_prior_holdings_or_accruals(result):
    packet = observations()
    packet.spot_data.loc[CLOCK[-1], ["mark_price", "interest_1h"]] = [110., -.001]
    packet.chain_ts.loc[packet.chain_ts.exchange_time == CLOCK[-1], "mark_price"] = .035
    changed = lesson.calculate(packet, contract=CALL)
    early = result.hourly.index.get_level_values("timestamp") < CLOCK[-1]
    pd.testing.assert_frame_equal(changed.hourly[early], result.hourly[early], check_exact=True)
    last = changed.hourly.loc[("long", "dynamic", "paid")].iloc[-1]
    close(last.premium, .035)
    close(last.funding, last.held * .001)
    assert not changed.totals.equals(result.totals)


@pytest.mark.parametrize(("fault", "message"), [
    ("terminal", "Missing terminal option mark"),
    ("option gap", "one option observation"),
    ("duplicate", "Duplicate observation"),
    ("clock", "consecutive UTC"),
    ("funding", "market interest_1h"),
    ("proxy", "funding_proxy"),
    ("perp", "perp_observed"),
    ("estimate", "Estimated marks"),
    ("future", "future forward"),
    ("trace", "Unmatched provenance"),
    ("units", "decimal ending-hour"),
    ("size", "contract size"),
    ("delta", "valid call delta"),
    ("forward", "Invalid option forward_price"),
    ("expiry", "final hour"),
])
def test_reject_incomplete_or_unobserved_inputs(fault, message):
    h = observations()
    if fault in ("terminal", "option gap"):
        keep = h.chain_ts.exchange_time != CLOCK[-1 if fault == "terminal" else 3]
        h = replace(h, chain_ts=h.chain_ts[keep], provenance=h.provenance[keep])
        h.spot_data["delivery_price"] = h.spot_data.close
    elif fault == "duplicate":
        h = replace(h, chain_ts=pd.concat([h.chain_ts, h.chain_ts]))
    elif fault == "clock":
        h = replace(h, spot_data=h.spot_data.drop(CLOCK[3]))
    elif fault == "funding":
        h.spot_data.loc[CLOCK[2], "interest_1h"] = np.nan
    elif fault == "proxy":
        h.spot_data.loc[CLOCK[2], "funding_proxy"] = True
    elif fault == "perp":
        h.spot_data.loc[CLOCK[2], "perp_observed"] = False
    elif fault == "estimate":
        h.provenance["estimated"] = True
    elif fault == "future":
        h.provenance["forward_source"] += pd.Timedelta(hours=1)
    elif fault == "trace":
        h = replace(h, provenance=h.provenance.iloc[1:])
    elif fault == "units":
        h.manifest["header"]["settings"]["units"]["interest_1h"] = "annual"
    elif fault == "size":
        h.chain_ts["contract_size"] = 1.
    elif fault == "delta":
        h.chain_ts["delta"] = np.nan
    elif fault == "forward":
        h.chain_ts["forward_price"] = 0.
    elif fault == "expiry":
        h.chain_ts["expiry"] += pd.Timedelta(hours=1)
    with pytest.raises(ValueError, match=message):
        lesson.calculate(h, contract=CALL)


def test_named_contract_and_pinned_local_read(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="explicitly"):
        lesson.calculate(observations())
    with pytest.raises(ValueError, match="Supply history"):
        lesson.calculate(contract=CALL)
    monkeypatch.setenv("OCA_CACHE_PATH", str(tmp_path))
    generation = "b" * 32

    def read():
        history = oca.load_local_deribit_history(
            "BTC", start=CLOCK[0], end=CLOCK[-1], generation=generation,
        )
        return lesson.calculate(history, contract=CALL)

    with pytest.raises(FileNotFoundError):
        read()
    folder = tmp_path / "deribit_history" / "BTC" / generation
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed history manifest"):
        read()


def test_standalone_import_dispatch_and_repeatability(result, tmp_path, monkeypatch, capsys):
    script = tmp_path / "delta_hedge.py"
    shutil.copyfile(lesson.__file__, script)
    monkeypatch.setattr(oca, "load_local_deribit_history", pytest.fail)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.chdir(tmp_path)
    ns = runpy.run_path(str(script))
    assert capsys.readouterr() == ("", "")
    with pytest.raises(ValueError, match="Unknown local case"):
        ns["run_local"](None)
    again = ns["calculate"]()
    for table, expected in zip(again[:3], result[:3], strict=True):
        pd.testing.assert_frame_equal(table, expected, check_exact=True)
    runpy.run_path(str(script), run_name="__main__")
    out, err = capsys.readouterr()
    assert not err and "option +1 USD | hedge -1 USD" in out
    assert all(label in out for label in ("long", "short", "unhedged", "dynamic", "zero_cost", "paid"))
    assert set(tmp_path.iterdir()) == {script}
