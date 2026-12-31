"""Audit same-hour futures closes and completed funding accruals for lesson 12."""

import gzip
import hashlib
import json
import math
import runpy
import shutil
import socket
import sys

import numpy as np
import pandas as pd
import pytest
from option_chain_analytics.deribit_history import HistoryRequest

from examples import perp_vs_futures as lesson


H = pd.Timedelta(hours=1)
START = pd.Timestamp("2024-01-08 01:00", tz="UTC")
END = START + 168 * H
ROLL = pd.Timestamp("2024-01-12 08:00", tz="UTC")
LATER = pd.Timestamp("2024-01-26 08:00", tz="UTC")
LAST = pd.Timestamp("2024-03-29 08:00", tz="UTC")
CLOCK = pd.date_range(START, periods=168, freq="h")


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


def close(actual, expected):
    np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12, equal_nan=False)


def test_every_live_hour_and_rollover(result):
    b = result.basis
    assert len(b) == 439 and (b.timestamp < b.expiry).all()
    assert list(result.hourly.index) == list(CLOCK)
    for t, group in b.groupby("timestamp"):
        symbols = ["BTC-26JAN24", "BTC-29MAR24"]
        if t < ROLL:
            symbols.insert(0, "BTC-12JAN24")
        assert group.symbol.tolist() == symbols
        assert group["rank"].tolist() == list(range(1, len(symbols) + 1))
        assert group.expiry.tolist() == ([ROLL] if t < ROLL else []) + [LATER, LAST]
        assert group.hours.tolist() == [(e - t).total_seconds() / 3600 for e in group.expiry]
    for symbol, rate in [("BTC-12JAN24", .06), ("BTC-26JAN24", -.03), ("BTC-29MAR24", .04)]:
        close(b.loc[b.symbol == symbol, "basis_ann"], rate)
    front = b[b["rank"] == 1].set_index("timestamp")
    assert front.at[ROLL - H, "hours"] == 1
    assert front.at[ROLL, "hours"] == 336
    assert result.daily.symbol.tolist() == ["BTC-12JAN24"] * 4 + ["BTC-26JAN24"] * 3


def test_last_24_completed_hours_and_nonoverlapping_week(result):
    x = result.hourly
    assert x.iloc[:23][["long_24h", "funding_ann", "long_ann"]].isna().all().all()
    # The VTS synthetic path begins 65 hours before the first requested hour end.
    rates = [1e-5 * math.cos(i / 72) for i in range(65, 233)]
    close(x.interest_1h, rates)
    trailing = [math.fsum(rates[i - 23:i + 1]) for i in range(23, 168)]
    close(x.funding_ann.iloc[23:], np.array(trailing) * 365)
    close(x.long_24h.iloc[23:], -np.array(trailing))
    close(x.long_ann.iloc[23:], -365 * np.array(trailing))
    assert list(result.daily.index) == list(CLOCK[23::24])
    assert result.daily.long_7d.iloc[:6].isna().all()
    assert result.daily.long_ann.iloc[0] < 0 < result.daily.long_ann.iloc[-1]
    close(result.daily.long_7d.iloc[-1], -math.fsum(rates))
    close(result.daily.funding_7d_ann.iloc[-1], math.fsum(rates) * 365 / 7)


def test_input_order_and_later_changes_leave_prior_quotes_unchanged(result):
    p, f, curve, expiries = lesson._synthetic()
    reverse = lesson._compare(p, f, curve.iloc[:, ::-1], dict(reversed(expiries.items())), "generated")
    for a, b in zip(reverse[:3], result[:3], strict=True):
        pd.testing.assert_frame_equal(a, b, check_exact=True)
    f = f.copy()
    f.iloc[-1] += .001
    curve.loc[CLOCK[-1], "BTC-26JAN24"] += 1.
    changed = lesson._compare(p, f, curve, expiries, "generated")
    for a, b in zip(changed[:3], result[:3], strict=True):
        if "timestamp" in a.columns:
            a, b = a[a.timestamp < CLOCK[-1]], b[b.timestamp < CLOCK[-1]]
        else:
            a, b = a.iloc[:-1], b.iloc[:-1]
        pd.testing.assert_frame_equal(a, b, check_exact=True)
    assert changed.daily.long_7d.iloc[-1] != result.daily.long_7d.iloc[-1]
    assert changed.daily.basis_ann.iloc[-1] != result.daily.basis_ann.iloc[-1]


def history(folder, ticker="BTC"):
    return lesson.SavedHistory(
        ticker + "-PERPETUAL", {ticker + "-26JAN24": LATER, ticker + "-12JAN24": ROLL},
        START, END, folder,
    )


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


# load_deribit_responses verifies the archive. Build artificial pages directly without transport.
def page(folder, request, price, rate, fault=None):
    spec = request.specification()
    root = folder / digest(encode(spec))
    lo, hi = spec["start_ms"], spec["end_exclusive_ms"]
    funding = request.kind == "funding"
    params = dict(instrument_name=spec["instrument"], start_timestamp=lo - int(funding),
                  end_timestamp=hi - 1)
    times = list(range(lo, hi, 3_600_000))
    if fault == "gap":
        times.pop(11)
    elif fault == "duplicate":
        times[1] = times[0]
    elif fault == "shift":
        times = [t + 3_600_000 for t in times]
    n = len(times)
    if funding:
        rows = [dict(timestamp=t, interest_1h=rate, interest_8h=.08,
                     index_price=100., prev_index_price=100.) for t in times]
        if fault == "eight":
            rows[0].pop("interest_1h")
    else:
        params["resolution"] = "60"
        rows = dict(status="ok", ticks=times, volume=[1.] * n, cost=[price] * n,
                    **{k: [price] * n for k in ("open", "high", "low", "close")})
        if fault == "zero":
            rows["close"][1] = 0.
    query = dict(host=spec["host"], method=spec["method"], params=params)
    target = root / digest(encode(query))
    target.mkdir(parents=True)
    raw = encode(dict(jsonrpc="2.0", result=rows))
    receipt = dict(query=query, sha256="0" * 64 if fault == "digest" else digest(raw),
                   bytes=len(raw), retrieved_utc="2024-04-01T00:00:00+00:00", items=n,
                   attempts=1, pagination={} if funding else {"status": "ok"})
    manifest = dict(request=spec, pages=[dict(page=target.name, **receipt)], rows=n,
                    identity=root.name, coverage=spec["kind"])
    (target / "response.json.gz").write_bytes(gzip.compress(raw, mtime=0))
    (target / "page.json").write_bytes(encode(receipt))
    (root / "manifest.json").write_bytes(b"{}" if fault == "manifest" else encode(manifest))


def archive(folder, ticker="BTC", rate=.00001, broken=None, fault=None):
    spec = history(folder, ticker)
    # Construct the bounds separately from the reader. The expiring series ends at 07:00.
    for kind, symbol, left, right, price in (
        ("candles", spec.perpetual, START - H, END - H, 100.),
        ("funding", spec.perpetual, START, END, 0.),
        ("future_candles", ticker + "-12JAN24", START - H, ROLL - H, 101.),
        ("future_candles", ticker + "-26JAN24", START - H, END - H, 99.),
    ):
        page(folder, HistoryRequest(kind, symbol, left, right), price, rate,
             fault if kind == broken else None)
    return spec


@pytest.mark.parametrize(("ticker", "rate"), [("BTC", .00001), ("ETH", 0.), ("ETH", -.00002)])
def test_saved_pages_and_constant_rate(tmp_path, ticker, rate):
    spec = archive(tmp_path, ticker, rate)
    original = {p: digest(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}
    study = lesson.calculate(spec)
    assert {p: digest(p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()} == original
    assert "supplied" in study.source
    assert list(study.hourly.index) == list(CLOCK)
    assert study.hourly.perpetual.eq(spec.perpetual).all()
    close(study.daily.funding_ann, rate * 8760)
    close(study.daily.long_ann, -rate * 8760)
    close(study.daily.long_7d.iloc[-1], -168 * rate)
    close(study.daily.funding_7d_ann.iloc[-1], rate * 8760)
    b = study.basis
    assert len(b) == 103 + 168
    assert b.symbol.iloc[0] == ticker + "-12JAN24"
    assert b.symbol.iloc[-1] == ticker + "-26JAN24"
    close(b.basis_ann.iloc[0], .01 * 8760 / 103)
    close(b.basis_ann.iloc[1], -.01 * 8760 / 439)
    assert b.loc[b.timestamp == ROLL, "symbol"].tolist() == [ticker + "-26JAN24"]
    assert not np.isclose(study.daily.funding_ann.iloc[0], .08 * 8760)


def test_multiple_oca_windows_use_exact_closes(tmp_path, monkeypatch):
    seen = []
    end = START + 29 * 24 * H
    spec = history(tmp_path)._replace(expiries={"BTC-29MAR24": LAST, "BTC-26JAN24": LATER}, end=end)

    def generated(request, folder):
        assert folder == tmp_path
        seen.append((request.kind, request.instrument, request.start, request.end))
        ticks = pd.date_range(request.start, request.end, freq=H, inclusive="left")
        if request.kind == "funding":
            return [dict(timestamp=t.value // 10**6, interest_1h=.00001, interest_8h=.9) for t in ticks]
        return [dict(ticks=t.value // 10**6, timestamp=t.value // 10**6,
                     close_time=(t + H).value // 10**6, close=100. + t.hour) for t in ticks]

    monkeypatch.setattr(lesson, "load_deribit_responses", generated)
    study = lesson.calculate(spec)
    split = START + 28 * 24 * H
    assert seen == [
        ("candles", spec.perpetual, START - H, split - H),
        ("candles", spec.perpetual, split - H, end - H),
        ("funding", spec.perpetual, START, split),
        ("funding", spec.perpetual, split, end),
        ("future_candles", "BTC-29MAR24", START - H, split - H),
        ("future_candles", "BTC-29MAR24", split - H, end - H),
        ("future_candles", "BTC-26JAN24", START - H, LATER - H),
    ]
    assert len(study.daily) == 29 and len(study.hourly) == 696
    close(study.hourly.perp_close, np.tile(np.arange(100., 124.), 29))
    close(study.daily.long_7d.iloc[6:], -.00168)
    close(study.basis.basis_ann, 0.)


@pytest.mark.parametrize(("kind", "fault", "reason"), [
    ("candles", "manifest", "Manifest"), ("candles", "digest", "digest"),
    ("candles", "shift", "coverage"), ("future_candles", "shift", "coverage"),
    ("future_candles", "zero", "Invalid candle"), ("future_candles", "gap", "coverage"),
    ("funding", "gap", "coverage"), ("funding", "duplicate", "coverage"),
    ("funding", "shift", "coverage"), ("funding", "eight", "interest_1h"),
])
def test_bad_pages_stop_without_substitution(tmp_path, kind, fault, reason):
    spec = archive(tmp_path, broken=kind, fault=fault)
    with pytest.raises(ValueError, match=reason) as exc:
        lesson.calculate(spec)
    message = str(exc.value)
    assert kind in message and "BTC-" in message and "2024-01-08" in message


def test_empty_archive_stays_empty(tmp_path):
    with pytest.raises(ValueError, match="No complete manifest"):
        lesson.calculate(history(tmp_path))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(("fault", "message"), [
    ("partial", "complete"), ("six days", "complete"), ("naive", "UTC hour"),
    ("off hour", "UTC hour"), ("missing", "UTC hour"), ("unknown", "Instrument"),
    ("ticker", "Instrument"), ("wrong date", "Instrument"), ("one", "at least two"),
    ("expired", "already expired"), ("uncovered", "No live future"),
])
def test_reject_incomplete_calendar_before_reading(tmp_path, fault, message):
    spec = history(tmp_path)
    if fault == "partial":
        spec = spec._replace(end=END + H)
    elif fault == "six days":
        spec = spec._replace(end=START + 144 * H)
    elif fault == "naive":
        spec = spec._replace(start=START.tz_localize(None))
    elif fault == "off hour":
        spec = spec._replace(start=START + pd.Timedelta(minutes=1))
    elif fault == "missing":
        spec.expiries["BTC-12JAN24"] = pd.NaT
    elif fault == "unknown":
        spec.expiries["BTC-PERPETUAL"] = LAST
    elif fault == "ticker":
        spec = spec._replace(perpetual="ETH-PERPETUAL")
    elif fault == "wrong date":
        spec.expiries["BTC-12JAN24"] = LATER
    elif fault == "one":
        spec.expiries.pop("BTC-12JAN24")
    elif fault == "expired":
        spec = spec._replace(start=ROLL, end=ROLL + 168 * H)
    elif fault == "uncovered":
        spec = spec._replace(end=START + 20 * 24 * H)
    with pytest.raises(ValueError, match=message):
        lesson.calculate(spec)


@pytest.mark.parametrize(("fault", "message"), [
    ("opening", "shifted hour"), ("eight", "interest_1h"), ("expired", "Expired future"),
    ("gap", "invalid"), ("duplicate", "duplicate"), ("price", "invalid"),
])
def test_reject_misalignment_before_calculation(fault, message):
    p, f, curve, expiries = lesson._synthetic()
    if fault == "opening":
        p.index = p.index - H
    elif fault == "eight":
        f = f.rename("interest_8h")
    elif fault == "expired":
        curve.loc[ROLL, "BTC-12JAN24"] = 100.
    elif fault == "gap":
        f.iloc[54] = np.nan
    elif fault == "duplicate":
        f = pd.concat([f, f.tail(1)])
    elif fault == "price":
        curve.loc[ROLL, "BTC-26JAN24"] = 0.
    with pytest.raises(ValueError, match=message):
        lesson._compare(p, f, curve, expiries, "faulty")


def test_standalone_import_dispatch_and_repeatability(tmp_path, monkeypatch, capsys, result):
    script = tmp_path / "perp_vs_futures.py"
    shutil.copyfile(lesson.__file__, script)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.chdir(tmp_path)
    ns = runpy.run_path(str(script))
    assert capsys.readouterr() == ("", "")
    with pytest.raises(ValueError, match="Unknown local case"):
        ns["run_local"](None)
    monkeypatch.setitem(ns["calculate"].__globals__, "load_deribit_responses", pytest.fail)
    again = ns["calculate"]()
    for actual, expected in zip(again[:3], result[:3], strict=True):
        pd.testing.assert_frame_equal(actual, expected, check_exact=True)
    runpy.run_path(str(script), run_name="__main__")
    out, err = capsys.readouterr()
    assert not err and all(s in out for s in ("Options book", "Seven-day", "BTC-12JAN24", "BTC-26JAN24"))
    assert set(tmp_path.iterdir()) == {script}
