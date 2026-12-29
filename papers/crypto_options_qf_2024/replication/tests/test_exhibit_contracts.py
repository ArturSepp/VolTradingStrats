"""Synthetic-only command and unit checks across the complete exhibit register."""

import json
import socket
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from papers.crypto_options_qf_2024.replication import (
    archive,
    exhibits,
    inputs,
    panels,
    run,
    validation,
)
from papers.crypto_options_qf_2024.replication.specs import MARKS, strategies


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("A synthetic exhibit attempted to use the network")

    monkeypatch.setattr(socket.socket, "connect", forbidden)


def _paths(coin, table, dates):
    x = np.arange(len(dates))
    return pd.DataFrame(
        {
            name: 1 + x * 0.000002 + 0.06 * np.sin(x / 17 + i / 3) + 0.025 * np.cos(x / (5 + i))
            for i, name in enumerate([coin, *strategies(table)])
        },
        index=dates,
    )


@pytest.fixture(scope="module")
def populated(tmp_path_factory):
    base = tmp_path_factory.mktemp("generated")
    template = Path(run.__file__).with_name("market.json")
    doc = json.loads(template.read_text(encoding="utf8"))
    doc["synthetic"] = True
    doc["roots"] = {"marks": "aligned", "archive": "exports", "panels": "panels"}
    for subdir in doc["roots"].values():
        (base / subdir).mkdir()
    manifest = base / "market.json"
    manifest.write_text(json.dumps(doc), encoding="utf8")
    panel = base / "panels"
    catalogue = []
    for j, coin in enumerate(("BTC", "ETH")):
        clock = MARKS.clock
        t = np.arange(len(clock))
        frame = pd.DataFrame(
            {
                "index_price": 150 + 6 * np.sin(t / 411),
                "funding_rate": (-1) ** j * (0.0001 + (t % 8) * 0.00001),
                "call_delta": np.where(clock.hour == 8, 0.35 + (t // 24 % 3) / 10, np.nan),
            },
            index=clock,
        )
        frame.to_csv(panel / f"{coin}_funding.csv")
        dates = pd.date_range("2020-01-01", "2022-12-31", tz="UTC")
        windows = []
        for i, tenor in enumerate(("1w", "1m", "1q")):
            sample = dates[31 * i :]
            windows.append((tenor, sample[0], sample[-1]))
            _paths(coin, 3, sample).to_csv(panel / f"{coin}_benchmark_strats_a_{tenor}Coin.csv")
        pd.DataFrame(windows, columns=["tenor", "start", "end"]).to_csv(
            panel / f"{coin}_windows.csv", index=False
        )
        for table in range(1, 6):
            name = f"synthetic_{coin}_{table}.csv"
            catalogue.append((table, coin, name, -99999))
            _paths(coin, table, archive.CLOCK).round(9).to_csv(base / "exports" / name)
    pd.DataFrame(catalogue, columns=["table", "coin", "source", "sharpe"]).to_csv(
        base / "aligned/archive_check.csv", index=False
    )
    days = pd.date_range("2019-04-02", "2024-05-06", freq="D", tz="UTC")
    t = np.arange(len(days))
    for k, name in panels.ACCOUNTS.items():
        price = 100 + 5 * np.cos(t / 13)
        nav = 1 + 0.07 * np.sin(t / k)
        data = pd.DataFrame(
            {"index_price": price, "nav_coin": nav, "nav_usd": price * nav}, index=days
        )
        data.to_csv(panel / f"BTC_{name}.csv")
    return manifest


def _invoke(monkeypatch, args):
    monkeypatch.setattr(sys, "argv", ["run", *map(str, args)])
    run.main()


@pytest.mark.parametrize("name", exhibits.EXHIBITS)
def test_registered(name, populated, tmp_path, monkeypatch):
    dest = tmp_path / "output"
    args = ["--exhibit", name, "--output", dest]
    if name not in ("figure-1", "figure-2"):
        args += ["--inputs", populated]
    _invoke(monkeypatch, args)
    report = json.loads((dest / "result.json").read_text())
    assert report["exhibit"] == name
    assert "Synthetic" in report["source"] or "Model illustration" in report["source"]
    assert not any(key.startswith(run.__package__ + ".local") for key in sys.modules)
    if name.startswith("figure"):
        assert (dest / f"{name}.png").read_bytes().startswith(b"\x89PNG")
    if name.startswith("table"):
        table = int(name[-1])
        assert report["rows"] == {"statistics": 26 if table < 3 else 30}
        values = pd.read_csv(dest / "statistics.csv")
        assert values.table.eq(table).all() and set(values.coin) == {"BTC", "ETH"}
        assert values.sharpe.ne(-99999).all()
    elif name == "figure-3":
        for sign, coin in ((1, "BTC"), (-1, "ETH")):
            daily = pd.read_csv(dest / f"{coin}_daily.csv", index_col=0, parse_dates=True)
            assert daily.index[0] == pd.Timestamp("2019-04-02", tz="UTC")
            assert daily.index[-1] == pd.Timestamp("2024-05-05", tz="UTC")
            rates = sign * 24 * (0.0001 + 3.5e-5) / 8
            np.testing.assert_allclose(daily.long_perpetual, -rates)
            expected = -rates * (0.35 + np.arange(len(daily)) % 3 / 10)
            np.testing.assert_allclose(daily.short_call_hedge, expected, rtol=0, atol=1e-14)
            np.testing.assert_allclose(daily.long_call_hedge, -expected, rtol=0, atol=1e-14)
            cumulative = pd.read_csv(dest / f"{coin}_cumulative.csv")
            np.testing.assert_allclose(cumulative.short_call_hedge, expected.cumsum())
    elif name in ("figure-4", "figure-5", "figure-6", "figure-7"):
        levels = pd.read_csv(dest / "levels.csv", index_col=0, parse_dates=True)
        assert levels.index[0] == pd.Timestamp("2019-04-02", tz="UTC")
        assert levels.index[-1] == pd.Timestamp("2024-05-06", tz="UTC")
        assert levels.hold_coin.eq(1).all()
        stats = pd.read_csv(dest / "performance.csv", index_col=0)
        returns = np.log(levels.nav_coin.to_numpy()[1:] / levels.nav_coin.to_numpy()[:-1])
        assert stats.loc["nav_coin", "vol"] == pytest.approx(returns.std(ddof=1) * np.sqrt(365))
        weekly = levels[levels.index.day_of_week == 2]
        check = pd.read_csv(dest / "usd_W-WED.csv", index_col=0, parse_dates=True)
        assert check.index.equals(weekly.index[1:])
        np.testing.assert_allclose(check.nav_usd, np.log1p(weekly.nav_usd.pct_change().dropna()))
        assert ("coin_D" in report["rows"]) == (name in ("figure-4", "figure-5"))
    elif name in ("figure-8", "figure-9"):
        counts = pd.read_csv(dest / "counts.csv", index_col=0)
        coin = "BTC" if name == "figure-8" else "ETH"
        for i, tenor in enumerate(("1w", "1m", "1q")):
            monthly = pd.read_csv(dest / f"{tenor}_months.csv")
            scored = pd.read_csv(dest / f"{tenor}_sharpe.csv", index_col=0)
            assert counts.loc[tenor].sum() == len(monthly) == 35 - i
            assert len(scored) == 15 and coin in scored.index
            order = np.argsort(monthly[coin].to_numpy())
            assert np.all(
                monthly.regime.iloc[order].map({"Bear": 0, "Normal": 1, "Bull": 2}).diff().iloc[1:]
                >= 0
            )
            tail = int(0.16 * (len(monthly) - 1)) + 1
            assert counts.loc[tenor, "Bear"] == counts.loc[tenor, "Bull"] == tail
            for key, row in scored.iterrows():
                r = monthly[key].to_numpy()
                scale = np.sqrt(12) / np.std(r, ddof=1)
                assert row.Total == pytest.approx(scale * np.mean(r))
                for label in ("Bear", "Normal", "Bull"):
                    mask = monthly.regime == label
                    assert row[label] == pytest.approx(scale * mask.mean() * r[mask].mean())


def test_catalogue_is_identity_only(populated, tmp_path, monkeypatch):
    dest = tmp_path / "tables"
    _invoke(monkeypatch, ["--study", "tables", "--inputs", populated, "--output", dest])
    result = pd.read_csv(dest / "archive/tables.csv", index_col=[0, 1, 2])
    assert result.index.is_unique and result.shape == (142, 9)
    assert np.isfinite(result.to_numpy()).all()
    for (table, coin), group in result.groupby(level=[0, 1]):
        nav = pd.read_csv(
            populated.parent / f"exports/synthetic_{coin}_{table}.csv", index_col=0
        ).iloc[::24]
        actual = group.droplevel([0, 1]).reindex(nav.columns)
        np.testing.assert_allclose(actual.total, 100 * (nav.iloc[-1] / nav.iloc[0] - 1))
        np.testing.assert_allclose(actual.vol, np.log(nav).diff().std() * 100 * np.sqrt(365))
        assert actual.sharpe.ne(-99999).all()


@pytest.mark.parametrize("name", exhibits.EXHIBITS[2:])
@pytest.mark.parametrize("fault", ["wrong-unit", "shifted-clock", "missing-input"])
def test_reject_bad_inputs(name, fault, populated, tmp_path, monkeypatch, capsys):
    doc = json.loads(populated.read_text())
    root = populated.parent
    doc["roots"] = {key: str(root / val) for key, val in doc["roots"].items()}
    if name.startswith("table"):
        key, file = "archive", f"synthetic_BTC_{name[-1]}.csv"
    elif name == "figure-3":
        key, file = "panels", "BTC_funding.csv"
    elif name in ("figure-8", "figure-9"):
        coin = "BTC" if name == "figure-8" else "ETH"
        key, file = "panels", f"{coin}_benchmark_strats_a_1wCoin.csv"
        windows = f"{coin}_windows.csv"
        (tmp_path / windows).write_bytes((root / key / windows).read_bytes())
    else:
        key, file = "panels", f"BTC_{panels.ACCOUNTS[int(name[-1])]}.csv"
    if fault == "wrong-unit":
        group, field = (
            ("panel_conventions", "funding_rate") if key == "panels" else ("conventions", "premium")
        )
        doc[group][field] = "percent"
        expected = "conventions"
    else:
        path = Path(doc["roots"][key]) / file
        doc["roots"][key] = str(tmp_path)
        expected = file
        if fault == "shifted-clock":
            frame = pd.read_csv(path, index_col=0, parse_dates=True)
            frame.index += pd.Timedelta(hours=1)
            frame.to_csv(tmp_path / file)
            expected = "shifted UTC"
    private = tmp_path / "market.json"
    private.write_text(json.dumps(doc))
    output = tmp_path / "result"
    with pytest.raises(SystemExit) as exc:
        _invoke(monkeypatch, ["--exhibit", name, "--inputs", private, "--output", output])
    message = capsys.readouterr().err
    assert exc.value.code == 2 and expected in message and "--reference" in message
    assert not output.exists()


def test_catalogue_rejects_repeated_sources(tmp_path):
    (tmp_path / "archive_check.csv").write_text(
        "table,coin,source\n1,BTC,a.csv\n1,BTC,b.csv\n1,ETH,c.csv\n"
    )
    with pytest.raises(ValueError, match="unique source"):
        exhibits.nav_table(tmp_path, tmp_path, 1)


def test_scan_rejects_bad_quotes(tmp_path):
    import pyarrow as pa
    from pyarrow import feather

    t = pd.Timestamp("2024-01-05 08:00", tz="UTC").as_unit("ns")
    file = tmp_path / "BTC_freq_H.feather"
    good = pd.DataFrame(
        [
            {
                "contract": "BTC-12JAN24-50000-C",
                "exchange_time": t,
                "source_time": t,
                "expiry": t + pd.Timedelta(days=7),
                "strike": 50000,
                "optiontype": "C",
                "underlying_price": 50000,
                "mark_price": 0.03,
                "mark_iv": 0.60,
                "delta": 0.51,
                "bid_price": 0.02,
                "ask_price": 0.04,
                "open_interest": 40,
                "multiplier": 1,
            }
        ]
    )
    for field in ("exchange_time", "expiry", "source_time"):
        good[field] = good[field].dt.as_unit("ns")
    for key, invalid in (
        ("open_interest", -1),
        ("multiplier", 5),
        ("source_time", t + pd.Timedelta(hours=1)),
        ("strike", 45000),
    ):
        bad = good.copy()
        bad.loc[0, key] = invalid
        feather.write_feather(bad, file)
        with pytest.raises(ValueError):
            validation.contracts("BTC", inputs.scan(file))
    feather.write_feather(good, file)
    quotes = inputs.scan(file, pa.array(good.contract))
    validation.contracts("BTC", quotes)
    assert len(quotes) == 1
