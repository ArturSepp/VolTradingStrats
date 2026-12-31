"""Independently price, size and settle the Friday accounts in lesson 9."""

from dataclasses import replace
import math
import runpy
import shutil
import socket
import sys
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
import option_chain_analytics as oca
from option_chain_analytics.deribit_history import DeribitHistory

import vol_trading_strats as vts
from examples import account_sizing as lesson


CLOCK = pd.date_range("2023-12-29 08:00", periods=5, freq="W-FRI", tz="UTC")
SPOTS = [100, 100, 120, 115, 117]
MODES = [
    "COIN_CONSTANT_TRADE_LEVEL", "COIN_NAV_LEVEL",
    "USD_CONSTANT_TRADE_LEVEL", "USD_NAV_LEVEL",
]


def close(actual, expected):
    np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12, equal_nan=False)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("Unexpected network access")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "sendto", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)


@pytest.fixture(scope="module")
def result():
    return lesson.calculate()


def test_common_lot_log_and_order(result):
    expected = []
    for week, strike in enumerate([100, 120, 115], 1):
        for action, t in [("add", CLOCK[week]), ("close", CLOCK[week + 1])]:
            for right in ("P", "C"):
                symbol = f"BTC-{CLOCK[week + 1]:%Y%m%d}-{right}-{strike}"
                expected.append((t, action, f"{week}-{right}", symbol, -0.5))
    assert list(result.model.columns) == list(vts.MODEL_PORTFOLIO_COLUMNS)
    assert list(result.model.itertuples(index=False, name=None)) == expected
    assert list(result.returns.index) == MODES
    for name in MODES:
        events = result.lots.loc[name]
        assert list(events[result.model.columns].itertuples(index=False, name=None)) == expected
        assert events.status.eq("executed").all()
        assert list(result.wealth.loc[name].index) == list(CLOCK)


@pytest.mark.parametrize("name", MODES)
def test_independent_premium_size_fee_and_two_wealth_paths(result, name):
    # At zero carry each ATM right is worth 2 Phi(sigma sqrt(T) / 2) - 1 coin.
    premium = math.erf(0.60 * math.sqrt(7 / 365) / math.sqrt(8))
    usd = name.startswith("USD")
    deposit = 100. if usd else 1.
    nav = deposit
    lots = result.lots.loc[name]
    path = result.wealth.loc[name]
    assert path.currency.eq("USD" if usd else "BTC").all()
    close(path.spot, SPOTS)
    close(path.iloc[0][["coin", "usd", "fee", "realized"]].to_numpy(float), [1, 100, 0, 0])
    for week in (1, 2, 3):
        start, end = SPOTS[week:week + 2]
        base = deposit if "CONSTANT" in name else nav
        quantity = 0.5 * base / (start if usd else 1.)
        credit = premium * (start if usd else 1.)
        fee = quantity * credit * 0.005
        entry = lots.iloc[4 * (week - 1):4 * (week - 1) + 2]
        exit_lots = lots.iloc[4 * (week - 1) + 2:4 * week]
        # Both allocations use the same snapshot, before either fee.
        for events in (entry, exit_lots):
            close(events.num_contracts, [-quantity] * 2)
            close(events.position_units, [-quantity] * 2)
        close(entry.exposure_usd, [-quantity * start] * 2)
        close(entry.fill_price, [credit] * 2)
        close(entry.option_fee, [fee, fee])
        close(exit_lots.option_fee, [0., 0.])
        close(path.fee.iloc[week], 2 * fee)
        after_fee = nav - 2 * fee
        close(path.coin.iloc[week], after_fee / start if usd else after_fee)
        close(path.usd.iloc[week], after_fee if usd else after_fee * start)
        payoffs = np.array([max(start - end, 0), max(end - start, 0)]) / (1. if usd else end)
        close(exit_lots.fill_price, payoffs)
        profit = quantity * (2 * credit - sum(payoffs)) - 2 * fee
        close(path.realized.iloc[week + 1], profit)
        nav += profit
    assert path.realized.iloc[2] < 0 < path.realized.iloc[3]
    final = [nav / SPOTS[-1], nav] if usd else [nav, nav * SPOTS[-1]]
    close(path.iloc[-1][["coin", "usd"]].to_numpy(float), final)
    close(result.returns.loc[name], [final[0] - 1, final[1] / 100 - 1])


def observations():
    """Generated observed-format packet. No access to provider data or user paths."""
    data = lesson.simulated_panel()
    chain = data.chain_ts.assign(contract_size=0.1)
    trace = chain[["exchange_time", "contract"]].assign(
        ticker="BTC", estimated=False, source_time=chain.exchange_time,
        forward_source=chain.exchange_time,
    )
    units = dict(price="coin", index="USD", forward="USD", multiplier="forward",
                 contract_size={"BTC": 0.1})
    manifest = dict(header=dict(ticker="BTC", generation="fixture", settings=dict(units=units)))
    return DeribitHistory(chain, data.spot_data, "BTC", trace, manifest)


def test_matching_prepared_history_and_unchanged_instructions(result):
    data = observations()
    original = data.chain_ts.copy(deep=True)
    observed = replace(data, chain_ts=original.iloc[::-1].copy())
    replay = vts.backtest_account_portfolio
    calls = []

    def record(*args, **kwargs):
        model = kwargs["model_portfolio"]
        pd.testing.assert_frame_equal(model, result.model)
        assert kwargs["account_specs"].delta_hedging is vts.DeltaHedging.NONE
        assert kwargs["settlement_policy"] is vts.OptionSettlementPolicy.CRYPTO_EXPIRY_MARK
        calls.append(model)
        return replay(*args, **kwargs)

    with patch.object(vts, "backtest_account_portfolio", record):
        actual = lesson.calculate(observed)
    assert len(calls) == 4
    for frame in calls:
        pd.testing.assert_frame_equal(frame, result.model)
    for frame, expected in zip(actual[:4], result[:4], strict=True):
        pd.testing.assert_frame_equal(frame, expected)
    pd.testing.assert_frame_equal(observed.chain_ts, original.iloc[::-1])
    assert "fixture" in actual.source and "supplied" in actual.source


def test_later_prices_cannot_change_prior_decisions_or_sizes(result):
    data = observations()
    # Change only the last expiry observation and the final spot.
    data.spot_data.loc[CLOCK[-1], ["close", "mark_price"]] = 130.
    x = data.chain_ts
    last = x.exchange_time == CLOCK[-1]
    x.loc[last, ["usd_multiplier", "forward_price"]] = 130.
    sign = np.where(x.optiontype == "C", 1, -1)
    x.loc[last, "mark_price"] = (sign * (130 - x.strike)).clip(lower=0.) / 130
    later = lesson.calculate(data)
    pd.testing.assert_frame_equal(later.model, result.model)
    for name in MODES:
        pd.testing.assert_frame_equal(later.lots.loc[name].iloc[:-2], result.lots.loc[name].iloc[:-2])
        pd.testing.assert_frame_equal(later.wealth.loc[name].iloc[:-1], result.wealth.loc[name].iloc[:-1])
    assert later.returns.coin.lt(result.returns.coin).all()


def test_future_roll_changes_only_the_new_selection():
    data = observations()
    before = lesson.calculate(data)
    # A different penultimate fixing changes the nearest strike at that decision.
    data.spot_data.loc[CLOCK[3], ["close", "mark_price"]] = 110.
    later = lesson.calculate(data)
    pd.testing.assert_frame_equal(later.model.iloc[:8], before.model.iloc[:8])
    assert later.model.contract.iloc[8:10].tolist() == ["BTC-20240126-P-110", "BTC-20240126-C-110"]
    for name in MODES:
        pd.testing.assert_frame_equal(later.wealth.loc[name].iloc[:3], before.wealth.loc[name].iloc[:3])


def test_observed_terminal_mark_is_required_and_used():
    data = observations()
    x = data.chain_ts
    target = (x.contract == "BTC-20240112-C-100") & (x.exchange_time == CLOCK[2])
    assert target.sum() == 1
    x.loc[target, "mark_price"] = 0.13
    lots = lesson.calculate(data).lots
    close(lots.loc[("COIN_NAV_LEVEL", 3), "fill_price"], 0.13)
    # A delivery price does not supply the missing option mark.
    data.spot_data["delivery_price"] = data.spot_data.close
    broken = replace(data, chain_ts=x[~target], provenance=data.provenance[~target])
    with pytest.raises(ValueError, match="Missing current option quote.*2024-01-12"):
        lesson.calculate(broken)


@pytest.mark.parametrize(("problem", "diagnostic"), [
    ("estimated", "Estimated marks"),
    ("future", "future forward"),
    ("duplicate", "Duplicate quote"),
    ("missing trace", "provenance keys"),
    ("hour", "Missing Friday"),
    ("perpetual", "observed perpetual"),
    ("units", "coin premiums"),
    ("quantity", "contract size"),
    ("timezone", "UTC timestamps"),
    ("mark", "Invalid option mark"),
    ("empty", "manifest"),
])
def test_incomplete_or_unobserved_packets_fail_closed(problem, diagnostic):
    data = observations()
    if problem == "estimated":
        data.provenance["estimated"] = True
    elif problem == "future":
        data.provenance["forward_source"] += pd.Timedelta(seconds=1)
    elif problem == "duplicate":
        data = replace(data, chain_ts=pd.concat([data.chain_ts] * 2))
    elif problem == "missing trace":
        data = replace(data, provenance=data.provenance.iloc[1:])
    elif problem == "hour":
        data = replace(data, spot_data=data.spot_data.drop(CLOCK[2]))
    elif problem == "perpetual":
        data.spot_data.loc[CLOCK[1], "perp_observed"] = False
    elif problem == "units":
        data.manifest["header"]["settings"]["units"]["price"] = "USD"
    elif problem == "quantity":
        data.chain_ts["contract_size"] = 1.
    elif problem == "timezone":
        data.spot_data.index = data.spot_data.index.tz_localize(None)
    elif problem == "mark":
        data.chain_ts["mark_price"] = np.nan
    elif problem == "empty":
        data.manifest.clear()
    with pytest.raises(ValueError, match=diagnostic):
        lesson.calculate(data)


def test_local_read_rejects_empty_and_corrupt_generation(tmp_path, monkeypatch):
    monkeypatch.setenv("OCA_CACHE_PATH", str(tmp_path))
    generation = "a" * 32

    def read():
        return lesson.calculate(oca.load_local_deribit_history(
            "BTC", start=CLOCK[0], end=CLOCK[-1], generation=generation,
        ))

    with pytest.raises(FileNotFoundError):
        read()
    folder = tmp_path / "deribit_history" / "BTC" / generation
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed history manifest"):
        read()


def test_isolated_import_dispatch_and_repeatability(tmp_path, monkeypatch, capsys, result):
    script = tmp_path / "account_sizing.py"
    shutil.copyfile(lesson.__file__, script)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.setattr(oca, "load_local_deribit_history", pytest.fail)
    namespace = runpy.run_path(str(script))
    assert capsys.readouterr() == ("", "")
    with pytest.raises(ValueError, match="Unknown local case"):
        namespace["run_local"](None)
    again = namespace["calculate"]()
    for frame, expected in zip(again[:4], result[:4], strict=True):
        pd.testing.assert_frame_equal(frame, expected, check_exact=True)
    runpy.run_path(str(script), run_name="__main__")
    out, err = capsys.readouterr()
    assert not err and all(name in out for name in MODES)
    assert "08:00 UTC" in out and "unhedged" in out and "115.280141" in out
    assert set(tmp_path.iterdir()) == {script}
