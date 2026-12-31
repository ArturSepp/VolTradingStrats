"""Audit Friday lots and independent mark-to-market wealth for lesson 11."""

from dataclasses import replace
import math
import runpy
import shutil
import socket
import sys

import numpy as np
import option_chain_analytics as oca
import pandas as pd
import pytest
from option_chain_analytics.deribit_history import DeribitHistory

import vol_trading_strats as vts
from examples import portfolio_rolls as lesson


SEED, FIRST, SECOND, THIRD = pd.date_range("2023-12-29 08:00", periods=4, freq="W-FRI", tz="UTC")
# Enumerated by hand. The two dates share three expiry pairs.
OPENINGS = {
    FIRST: ("20240112", "20240119", "20240126", "20240202"),
    SECOND: ("20240119", "20240126", "20240202", "20240209"),
    THIRD: ("20240126", "20240202", "20240209", "20240216"),
}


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


def packet(ticker="BTC"):
    data = lesson.simulated_panel()
    size = .1 if ticker == "BTC" else 1.
    x = data.chain_ts.assign(contract_size=size)
    x["contract"] = x.contract.str.replace("BTC", ticker)
    trace = x[["exchange_time", "contract"]].assign(
        ticker=ticker, source_time=x.exchange_time, estimated=False,
        forward_source=x.exchange_time - pd.Timedelta(seconds=1),
    )
    units = dict(price="coin", index="USD", forward="USD", multiplier="forward",
                 contract_size={ticker: size})
    header = dict(ticker=ticker, generation="generated", settings=dict(units=units))
    return DeribitHistory(x, data.spot_data, ticker, trace, {"header": header})


def subset(h, keep):
    return replace(h, chain_ts=h.chain_ts.loc[keep], provenance=h.provenance.loc[keep])


def expected_model():
    rows = []

    def emit(t, action, opened, dates):
        for date in dates:
            for right in ("P", "C"):
                key = f"{opened}-{date}-{right}"
                rows.append((t, action, key, f"BTC-{date}-{right}-100", -.0625))

    emit(FIRST, "add", "20240105", OPENINGS[FIRST])
    emit(SECOND, "close", "20240105", ("20240112",))
    emit(SECOND, "add", "20240112", OPENINGS[SECOND])
    emit(THIRD, "close", "20240105", ("20240119", "20240126", "20240202"))
    emit(THIRD, "close", "20240112", ("20240119",))
    emit(THIRD, "add", "20240119", OPENINGS[THIRD])
    return pd.DataFrame(rows, columns=vts.MODEL_PORTFOLIO_COLUMNS)


def close(actual, expected):
    np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12, equal_nan=False)


def test_hand_enumerated_calendar_and_signed_instructions(result):
    expected = expected_model()
    pd.testing.assert_frame_equal(result.model, expected, check_exact=True)
    for t, dates in OPENINGS.items():
        choices = result.choices.loc[result.choices.timestamp == t]
        assert choices.expiry.dt.strftime("%Y%m%d").tolist() == list(dates)
        assert choices.expiry.dt.hour.eq(8).all() and choices.expiry.dt.day_of_week.eq(4).all()
        assert choices.put.tolist() == [f"BTC-{day}-P-100" for day in dates]
        assert choices.call.tolist() == [f"BTC-{day}-C-100" for day in dates]
        assert choices.strike.eq(100.).all()
        assert choices.allocated_size.sum() == -.25
    assert result.choices.iloc[-1].spot == 106.25  # Equal distance to 100 and 112.5.
    assert result.choices.due.iloc[:4].tolist() == [SECOND, THIRD, THIRD, THIRD]


def test_fills_and_wealth_match_independent_mark_changes(result):
    x = lesson.simulated_panel().chain_ts.set_index(["exchange_time", "contract"])
    expected = expected_model()
    fills = result.fills
    pd.testing.assert_frame_equal(fills[list(expected.columns)].reset_index(drop=True), expected,
                                  check_dtype=False, check_exact=True)
    assert fills.status.eq("executed").all()
    close(fills.position_units, -.125)
    close(fills.num_contracts, -.125)
    close(fills.fill_price, [x.at[(r.timestamp, r.contract), "mark_price"] for r in expected.itertuples()])
    # At mark fills only the previous holdings contribute. Count repeated tickers twice.
    wealth = [2., 2.]
    for start, end, held in (
        (FIRST, SECOND, OPENINGS[FIRST]),
        (SECOND, THIRD, ("20240119", "20240126", "20240202", *OPENINGS[SECOND])),
    ):
        contracts = [f"BTC-{date}-{right}-100" for date in held for right in "PC"]
        pnl = math.fsum(.125 * (x.at[(start, c), "mark_price"] - x.at[(end, c), "mark_price"])
                        for c in contracts)
        wealth.append(wealth[-1] + pnl)
    assert list(result.nav.index) == [SEED, FIRST, SECOND, THIRD]
    close(result.nav, wealth)


def test_same_contract_close_keep_and_add_are_independent(result):
    symbol = "BTC-20240126-P-100"
    old, retained, new = [f"{date}-20240126-P" for date in ("20240105", "20240112", "20240119")]

    def lots(frame):
        return frame.loc[(frame.timestamp == THIRD) & (frame.contract == symbol), "trade_id"].tolist()

    assert lots(result.before) == [old, retained]
    assert lots(result.model) == [old, new]
    assert lots(result.after) == [retained, new]
    assert result.before.groupby("timestamp").size().tolist() == [8, 14]
    assert result.after.groupby("timestamp").size().tolist() == [8, 14, 14]
    assert result.before.allocated_size.eq(-.0625).all() and result.after.allocated_size.eq(-.0625).all()
    assert result.model.loc[result.model.timestamp == THIRD, "log_type_model"].tolist() == (
        ["close"] * 8 + ["add"] * 8
    )
    data = lesson.simulated_panel()
    partial = result.model.copy()
    partial.loc[partial.trade_id.eq(old) & partial.log_type_model.eq("close"), "allocated_size"] /= 2
    with pytest.raises(vts.ModelPortfolioError, match="whole lot"):
        vts.validate_model_portfolio(partial, data=data, account_clock=data.spot_data.index,
                                     settlement_policy=vts.OptionSettlementPolicy.CRYPTO_EXPIRY_MARK)


def test_partial_allocation_does_not_change_selection(result):
    half = lesson.calculate(allocation=.125)
    pd.testing.assert_frame_equal(half.model.drop(columns="allocated_size"),
                                  result.model.drop(columns="allocated_size"), check_exact=True)
    close(half.model.allocated_size, -.03125)
    close(half.fills.position_units, -.0625)
    close(half.nav - 2., (result.nav - 2.) / 2)
    for bad in (0., -.1, 1.01, np.nan, True):
        with pytest.raises(ValueError, match="allocation"):
            lesson.calculate(allocation=bad)


@pytest.mark.parametrize("ticker", ["BTC", "ETH"])
def test_shuffled_observations_and_exchange_sizes(ticker, result):
    h = packet(ticker)
    replay = lesson.calculate(replace(h, chain_ts=h.chain_ts.iloc[::-1],
                                     provenance=h.provenance.sample(frac=1., random_state=4)))
    assert ticker in replay.source and "generated" in replay.source and "supplied" in replay.source
    expected = expected_model()
    expected["contract"] = expected.contract.str.replace("BTC", ticker)
    pd.testing.assert_frame_equal(replay.model, expected, check_exact=True)
    close(replay.fills.position_units, -.125)
    close(replay.nav, result.nav)


def test_expiry_tie_and_spot_take_priority_over_forward():
    h = packet()
    x = h.chain_ts
    first = (x.exchange_time == FIRST) & (x.expiry == SECOND)
    x.loc[first, ["forward_price", "usd_multiplier"]] = 112.5
    # An additional put identifies the same expiry and strike under a distinct ticker.
    alias = first & (x.contract == "BTC-20240112-P-100")
    name = "BTC-20240112-P-100-A"
    extra = alias | (x.contract.eq("BTC-20240112-P-100") & x.exchange_time.eq(SECOND))
    x2 = pd.concat([x.loc[extra].assign(contract=name), x], ignore_index=True)
    trace = pd.concat([h.provenance.loc[extra].assign(contract=name), h.provenance], ignore_index=True)
    selected = lesson.calculate(replace(h, chain_ts=x2, provenance=trace))
    assert selected.choices.iloc[0].put == "BTC-20240112-P-100"
    assert selected.choices.iloc[0].strike == 100.
    assert len(selected.choices) == 12


def test_truncated_future_and_changed_final_observations(result):
    h = packet()
    shorter = subset(h, h.chain_ts.exchange_time <= SECOND)
    partial = lesson.calculate(replace(shorter, spot_data=h.spot_data.loc[:SECOND]))
    h.spot_data.loc[THIRD, "close"] = 109.
    h.chain_ts.loc[(h.chain_ts.exchange_time == THIRD) & (h.chain_ts.expiry == THIRD), "mark_price"] = .1
    changed = lesson.calculate(h)
    assert changed.choices.iloc[-1].strike == 112.5 and changed.nav.iloc[-1] != result.nav.iloc[-1]
    for replay in (partial, changed):
        for actual, expected in zip(replay[:5], result[:5], strict=True):
            pd.testing.assert_frame_equal(actual.loc[actual.timestamp <= SECOND],
                                          expected.loc[expected.timestamp <= SECOND], check_exact=True)
        pd.testing.assert_series_equal(replay.nav.loc[:SECOND], result.nav.loc[:SECOND], check_exact=True)


@pytest.mark.parametrize(("fault", "message"), [
    ("universe", "insufficient strike universe"), ("expiry", "overlapping maturities unavailable"),
    ("leg", "absent required leg"), ("close", "missing close mark"), ("held", "holding mark"),
    ("duplicate", "duplicate contract observation"), ("identity", "unstable contract"),
    ("clock", "every Friday"), ("source", "current quotes"), ("forward", "future forward"),
    ("estimate", "Estimated marks"), ("trace", "Unmatched provenance"),
    ("units", "coin premiums"), ("size", "contract size"), ("generation", "generation"),
    ("perpetual", "observed perpetual"), ("bid", "absent required leg"),
    ("timezone", "UTC timestamps"), ("delta", "Invalid live delta"),
])
def test_bad_universe_or_provenance_fails_closed(fault, message):
    h = packet()
    x = h.chain_ts
    first = x.exchange_time.eq(FIRST)
    put = x.contract.eq("BTC-20240112-P-100")
    if fault == "universe":
        h = subset(h, x.strike == 100.)
    elif fault == "expiry":
        h = subset(h, ~(first & x.expiry.eq(SECOND)))
    elif fault == "leg":
        h = subset(h, ~(first & put))
    elif fault == "close":
        h = subset(h, ~(x.exchange_time.eq(SECOND) & put))
    elif fault == "held":
        x.loc[x.exchange_time.eq(SECOND) & x.contract.eq("BTC-20240126-P-100"), "mark_price"] = np.nan
    elif fault == "duplicate":
        h = replace(h, chain_ts=pd.concat([x, x.head(1)]))
    elif fault == "identity":
        x.loc[first & put, "strike"] = 101.
    elif fault == "clock":
        h = replace(h, spot_data=h.spot_data.drop(SECOND))
    elif fault == "source":
        h.provenance["source_time"] -= pd.Timedelta(hours=1)
    elif fault == "forward":
        h.provenance["forward_source"] += pd.Timedelta(hours=1)
    elif fault == "estimate":
        h.provenance["estimated"] = True
    elif fault == "trace":
        h = replace(h, provenance=h.provenance.iloc[1:])
    elif fault == "units":
        h.manifest["header"]["settings"]["units"]["price"] = "USD"
    elif fault == "size":
        x["contract_size"] = 1.
    elif fault == "generation":
        h.manifest["header"].pop("generation")
    elif fault == "perpetual":
        h.spot_data.loc[SECOND, "perp_observed"] = False
    elif fault == "bid":
        x.loc[first & put, "bid_price"] = 0.
    elif fault == "timezone":
        h.provenance["exchange_time"] = h.provenance.exchange_time.dt.tz_localize(None)
    elif fault == "delta":
        x.loc[first & put, "delta"] = np.nan
    with pytest.raises(ValueError, match=message):
        lesson.calculate(h)


def test_missing_or_corrupt_pinned_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("OCA_CACHE_PATH", str(tmp_path))
    generation = "c" * 32

    def read():
        return lesson.calculate(oca.load_local_deribit_history(
            "BTC", start=SEED, end=THIRD, generation=generation,
        ))

    with pytest.raises(FileNotFoundError):
        read()
    folder = tmp_path / "deribit_history" / "BTC" / generation
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed history manifest"):
        read()


def test_standalone_import_dispatch_and_repeatability(tmp_path, monkeypatch, capsys, result):
    script = tmp_path / "portfolio_rolls.py"
    shutil.copyfile(lesson.__file__, script)
    monkeypatch.setattr(oca, "load_local_deribit_history", pytest.fail)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.chdir(tmp_path)
    ns = runpy.run_path(str(script))
    assert capsys.readouterr() == ("", "")
    with pytest.raises(ValueError, match="Unknown local case"):
        ns["run_local"](None)
    again = ns["calculate"]()
    for actual, expected in zip(again[:5], result[:5], strict=True):
        pd.testing.assert_frame_equal(actual, expected, check_exact=True)
    pd.testing.assert_series_equal(again.nav, result.nav, check_exact=True)
    runpy.run_path(str(script), run_name="__main__")
    out, err = capsys.readouterr()
    assert not err and all(s in out for s in ("25% per right", "before and after", "keep", "close", "add"))
    assert set(tmp_path.iterdir()) == {script}
