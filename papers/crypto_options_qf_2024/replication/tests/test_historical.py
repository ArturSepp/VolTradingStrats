"""Independent, generated checks for the historical display conventions."""

import json
import socket
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from papers.crypto_options_qf_2024.replication import run
from papers.crypto_options_qf_2024.replication.specs import strategies

DAYS = pd.date_range("2019-04-02", "2024-05-06", tz="UTC", freq="D")
HOURS = pd.date_range("2019-04-01", "2024-05-06", tz="UTC", freq="h")
TENORS = ["1w", "1m", "1q"]


@pytest.fixture
def study(tmp_path, monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail("A figure tried to connect to the network")

    monkeypatch.setattr(socket.socket, "connect", offline)
    panel = tmp_path / "panels"
    panel.mkdir()
    manifest = tmp_path / "market.json"
    template = Path(run.__file__).with_name("market.json")
    doc = json.loads(template.read_text(encoding="utf-8"))
    doc.update(roots={"panels": "panels"}, synthetic=True)
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    return panel, manifest, tmp_path / "result"


def _invoke(study, monkeypatch, *args):
    _, manifest, out = study
    argv = ["run", "--historical", *args, "--inputs", str(manifest), "--output", str(out)]
    monkeypatch.setattr(sys, "argv", argv)
    run.main()


def _render(study, monkeypatch, number):
    name = f"figure-{number}"
    _invoke(study, monkeypatch, "--exhibit", name)
    out = study[2]
    record = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert record["mode"] == "historical" and record["exhibit"] == name
    assert "Synthetic" in record["source"] and record["limitations"]
    assert (out / f"{name}.png").read_bytes().startswith(b"\x89PNG")
    return out


def _funding():
    t = np.arange(len(HOURS))
    quotes = pd.DataFrame(
        {
            "index_price": 100 + 7 * np.sin(t / 375),
            "funding_rate": (1 + t % 8) * 1e-5,
            "call_delta": np.where(HOURS.hour == 8, 0.3 + 0.1 * (t // 24 % 4), np.nan),
        },
        index=HOURS,
    )
    quotes.iloc[25, 1] = np.nan
    quotes.iloc[48:72, 1] = np.nan
    quotes.iloc[-1, 1] = -0.003
    return quotes


def test_funding_clocks_and_signed_cash(study, monkeypatch):
    quotes = _funding()
    for coin, sign in [("BTC", 1), ("ETH", -1)]:
        quotes.assign(funding_rate=sign * quotes.funding_rate).to_csv(
            study[0] / f"{coin}_funding.csv"
        )
    out = _render(study, monkeypatch, 3)
    values = quotes.funding_rate.to_numpy()
    blocks = values[:-1].reshape(-1, 3, 8)
    means = np.nansum(blocks, axis=2) / np.maximum(np.isfinite(blocks).sum(axis=2), 1)
    rates = np.r_[means.sum(axis=1), values[-1]]
    delta = np.r_[0, quotes.call_delta.dropna().values]
    for coin, sign in [("BTC", 1), ("ETH", -1)]:
        daily = pd.read_csv(out / f"{coin}_daily.csv", index_col=0, parse_dates=True)
        assert daily.index.equals(HOURS[::24])
        assert daily.quote_count.iloc[[0, 1, 2, -1]].tolist() == [24, 23, 0, 1]
        assert pd.DatetimeIndex(pd.to_datetime(daily.hedge_time)).equals(
            HOURS[::24] + pd.Timedelta(hours=8)
        )
        expected = sign * np.column_stack([-rates, -rates * delta, rates * delta])
        keys = ["long_perpetual", "short_call_hedge", "long_call_hedge"]
        np.testing.assert_allclose(daily[keys], expected, atol=1e-14, rtol=0)
        cum = pd.read_csv(out / f"{coin}_cumulative.csv")
        np.testing.assert_allclose(cum[keys], expected.cumsum(axis=0), atol=1e-12, rtol=0)


@pytest.mark.parametrize("number", [4, 5, 6, 7])
def test_account_curves_and_return_samples(study, monkeypatch, number):
    t = np.arange(len(DAYS))
    price = 93 + 0.01 * t + 5 * np.sin(t / 19)
    path = 1 + 0.05 * np.sin(t / 7) + t * 1e-5
    index = DAYS + pd.Timedelta(hours=8 if number < 6 else 0)
    frame = pd.DataFrame({"index_price": price}, index=index)
    name = {4: "overwrite", 5: "funded_put", 6: "straddle_coin", 7: "straddle_usd"}[number]
    if number < 6:
        btc, usd = path, price * path
        frame["nav_coin"], frame["nav_usd"] = btc, usd
    elif number == 6:
        btc = frame["nav_coin"] = path
        usd = price[0] + np.cumsum(np.diff(path, prepend=1)) * price
    else:
        usd = frame["nav_usd"] = 92 * path
        btc = 92 / price[0] + np.cumsum(np.diff(usd, prepend=92)) / price
    frame.to_csv(study[0] / f"BTC_{name}.csv")
    out = _render(study, monkeypatch, number)
    levels = pd.read_csv(out / "levels.csv", index_col=0, parse_dates=True)
    assert levels.index.equals(index)
    np.testing.assert_allclose(levels[["nav_coin", "nav_usd"]], np.column_stack([btc, usd]))
    fits = pd.read_csv(out / "fits.csv", index_col=0)
    for unit, account in [("coin", btc), ("usd", usd)]:
        tag = unit + ("_D" if number < 6 else "_W-WED")
        sample = pd.read_csv(out / f"{tag}.csv", index_col=0, parse_dates=True)
        use = np.arange(len(index))
        stamps = index
        if number >= 6:
            use = np.r_[0, use[index.day_of_week == 2], len(index) - 1]
            stamps = index[use[:-1]].append(index[-1:] + pd.Timedelta(hours=23))
        assert sample.index.equals(stamps[1:])
        x = np.diff(price[use]) / price[use[:-1]]
        y = np.diff(account[use]) / account[use[:-1]]
        if number >= 6:
            assert x[-1] and y[-1]
            y[-1] = 0  # Last sampled daily NAV carries, spot still moves.
        np.testing.assert_allclose(sample.index_price, x, atol=1e-12)
        np.testing.assert_allclose(sample[f"nav_{unit}"], y, atol=1e-12)
        poly = np.polyfit(x, y, 2)
        predicted = np.polyval(poly, x)
        r2 = 1 - np.var(predicted - y) / np.var(y)
        np.testing.assert_allclose(sample.fitted, predicted, atol=1e-11)
        np.testing.assert_allclose(fits.loc[tag], [*poly[::-1], r2], atol=1e-10)


@pytest.mark.parametrize("number,coin", [(8, "BTC"), (9, "ETH")])
def test_growth_attribution(study, monkeypatch, number, coin):
    root = study[0]
    windows = pd.DataFrame({"tenor": TENORS, "start": DAYS[0], "end": DAYS[-1]})
    windows.to_csv(root / f"{coin}_windows.csv", index=False)
    t = np.arange(len(DAYS))
    series = {}
    for k, tenor in enumerate(TENORS):
        frame = pd.DataFrame(
            {
                label: 1 + 0.1 * np.cos(t / (23 + j) + k) + 0.0002 * t
                for j, label in enumerate([coin, *strategies(3)])
            },
            index=DAYS,
        )
        series[tenor] = frame
        frame.to_csv(root / f"{coin}_benchmark_strats_a_{tenor}Coin.csv")
    out = _render(study, monkeypatch, number)
    counts = pd.read_csv(out / "counts.csv", index_col=0)
    dates = DAYS[DAYS.is_month_end | DAYS.isin(DAYS[[0, -1]])]
    for tenor, frame in series.items():
        nav = frame.loc[dates].values
        changes = np.diff(nav, axis=0) / nav[:-1]
        lo, hi = np.percentile(changes[:, 0], [17, 83])
        names = ["Bear", "Normal", "Bull"]
        labels = np.select([changes[:, 0] <= lo, changes[:, 0] > hi], ["Bear", "Bull"], "Normal")
        monthly = pd.read_csv(out / f"{tenor}_months.csv", index_col=0, parse_dates=True)
        assert len(monthly) == 62 and monthly.index.equals(dates[1:])
        np.testing.assert_array_equal(monthly.regime, labels)
        sums = np.column_stack([changes[labels == name].sum(axis=0) for name in names])
        weights = np.array([(labels == name).mean() for name in names])
        np.testing.assert_allclose(counts.loc[tenor, names], weights * 62)
        growth = (nav[-1] / nav[0]) ** (365.25 / (len(DAYS) - 1)) - 1
        vol = np.diff(np.log(frame.values), axis=0).std(axis=0, ddof=1) * np.sqrt(365)
        parts = np.expm1(sums * 12 / 62)
        parts += np.outer(growth - parts.sum(axis=1), weights)
        scores = pd.read_csv(out / f"{tenor}_sharpe.csv", index_col=0)
        assert list(scores) == [*names, "Total"] and scores.index.equals(frame.columns)
        expected = np.column_stack([parts, growth]) / vol[:, None]
        np.testing.assert_allclose(scores, expected, atol=1e-10, rtol=1e-10)


@pytest.mark.parametrize(
    "action",
    [("--exhibit", "figure-1"), ("--exhibit", "table-1"), ("--study", "tables"), ("--fixture",)],
)
def test_scope(study, monkeypatch, capsys, action):
    with pytest.raises(SystemExit) as exc:
        _invoke(study, monkeypatch, *action)
    assert exc.value.code == 2 and "--historical requires" in capsys.readouterr().err
    assert not study[2].exists()


@pytest.mark.parametrize("fault", ["delta", "clock", "units", "output"])
def test_invalid_panels(study, monkeypatch, capsys, fault):
    root, _, out = study
    if fault == "delta":
        quotes = _funding()
        quotes.iloc[8, 2] = np.nan
        quotes.to_csv(root / "BTC_funding.csv")
        number, message = 3, "delta"
    elif fault == "output":
        out.mkdir()
        (out / "keep").write_text("intact", encoding="utf-8")
        number, message = 8, "empty"
    else:
        clock = DAYS if fault == "clock" else DAYS + pd.Timedelta(hours=8)
        frame = pd.DataFrame({"index_price": 1, "nav_coin": 1, "nav_usd": 2}, index=clock)
        frame.to_csv(root / "BTC_overwrite.csv")
        number, message = 4, "timestamp" if fault == "clock" else "units"
    with pytest.raises(SystemExit) as exc:
        _invoke(study, monkeypatch, "--exhibit", f"figure-{number}")
    assert exc.value.code == 2 and message in capsys.readouterr().err
    if fault == "output":
        assert (out / "keep").read_text(encoding="utf-8") == "intact"
    else:
        assert not out.exists()
