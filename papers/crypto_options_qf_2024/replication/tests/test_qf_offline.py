"""S3 conventions are testable without access to restricted histories."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from papers.crypto_options_qf_2024.replication import run
from papers.crypto_options_qf_2024.replication.inputs import observations
from papers.crypto_options_qf_2024.replication.specs import QUOTED, STRADDLE
from vol_trading_strats.backtest.execution import Costs, Price
from vol_trading_strats.backtest.funding import Funding, hourly_rates
from vol_trading_strats.backtest.inverse import backtest_inverse


def test_reference_command_offline(tmp_path, monkeypatch, capsys):
    import sys

    monkeypatch.setattr(sys, "argv", ["run", "--reference", "--output", str(tmp_path)])
    run.main()
    assert "Historical comparison unavailable" in capsys.readouterr().out
    cells = pd.read_csv(tmp_path / "synthetic_comparison.csv")
    assert len(cells) == 18 and cells.printed_match.all()
    assert set(cells.account) == {"SIM"}
    assert set(cells.unit) == {"%", "ratio"}
    monkeypatch.setattr(sys, "argv", ["run", "--study", "oos"])
    with pytest.raises(SystemExit) as exc:
        run.main()
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "BTC_raw.parquet" in error and "--inputs" in error and "--fixture" in error


def test_example_provenance_and_precision(tmp_path):
    import json
    import shutil

    from papers.crypto_options_qf_2024.replication.comparison import EXAMPLE, read_bundle

    folder = shutil.copytree(EXAMPLE, tmp_path / "example")
    file = folder / "manifest.json"
    clean = json.loads(file.read_text(encoding="utf8"))
    for key, value in [
        ("rows", 0),
        ("units", "decimal"),
        ("precision", {"sharpe": 3}),
        ("source", ""),
    ]:
        changed = json.loads(json.dumps(clean))
        changed["tables"]["published.csv"][key] = value
        file.write_text(json.dumps(changed), encoding="utf8")
        with pytest.raises(ValueError):
            read_bundle(folder)
    file.write_text(json.dumps(clean), encoding="utf8")
    (folder / "archive_check.csv").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        read_bundle(folder)


def test_market_manifest_and_funding(tmp_path):
    import json

    from papers.crypto_options_qf_2024.replication import validation

    manifest = tmp_path / "market.json"
    doc = json.loads(Path(run.__file__).with_name("market.json").read_text())
    doc["roots"] = {"oos": "local"}
    cache = tmp_path / "local"
    cache.mkdir()
    for coin in ("BTC", "ETH"):
        for name in (f"{coin}_meta.csv", f"{coin}_raw.parquet", f"price_{coin}.parquet"):
            (cache / name).touch()
    manifest.write_text(json.dumps(doc))
    assert validation.paths("oos", tmp_path, manifest)["oos"] == cache
    doc["conventions"]["multiplier"] = 100
    manifest.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="conventions"):
        validation.paths("oos", tmp_path, manifest)
    data, _ = run.fixture()
    px = data.spot_data.iloc[:2].assign(
        perp_observed=True, source="Deribit interest_1h", spot_source="perpetual index"
    )
    validation.prices(px, px.index)
    for key, bad in [
        ("mark_price", 0),
        ("index_price", -1),
        ("fund", np.nan),
        ("last_price", np.inf),
        ("funding_proxy", True),
        ("perp_observed", False),
        ("source_time", px.index + pd.Timedelta(hours=1)),
    ]:
        with pytest.raises(ValueError):
            validation.prices(px.assign(**{key: bad}), px.index)
    with pytest.raises(ValueError, match="UTC"):
        validation.prices(px.tz_localize(None), px.index)


def test_empirical_option_validation():
    from papers.crypto_options_qf_2024.replication.validation import options

    data, orders = run.fixture()
    order = orders.iloc[:1].copy()
    quote = data.chain_ts.iloc[:2].copy()
    symbol = f"BTC-12JAN24-{quote.strike.iloc[0]}-C"
    quote = quote.assign(mark_iv=0.55, contract=symbol)
    order["ATM C"] = symbol

    def validate(x):
        options("BTC", x, order, ["ATM C"], reconstructed=False)

    validate(quote)
    for key, bad in [
        ("source_time", quote.exchange_time + pd.Timedelta(hours=1)),
        ("mark_iv", 55),
        ("delta", -0.5),
        ("bid_price", 1e3),
        ("contract", "BTC-12JAN24-99-P"),
        ("multiplier", 100),
        ("strike", 99),
        ("mark_price", -1),
        ("estimated", True),
    ]:
        with pytest.raises(ValueError):
            validate(quote.assign(**{key: bad}))
    prior = quote.assign(
        estimated=True,
        source_time=quote.exchange_time - pd.Timedelta(hours=1),
        bid_price=np.nan,
        ask_price=np.nan,
    )
    with pytest.raises(ValueError, match="prior"):
        options(
            "BTC", prior, order.assign(forward_source=order.entry), ["ATM C"], reconstructed=True
        )


@pytest.mark.parametrize(
    "rule,expected",
    [(Price.MARK, [0.08, 0.08]), (Price.MID, [0.06, 0.06]), (Price.SIDE, [0.04, 0.08])],
)
def test_fills_separate_from_fees(rule, expected):
    orders = np.array([-1.0, 2.0])
    costs = Costs(rule, Price.MID, 0.005, 0.0005)
    price, fee = costs.option(orders, 0.08, 0.04, 0.08)
    np.testing.assert_allclose(np.broadcast_to(price, orders.shape), expected)
    np.testing.assert_allclose(fee, [-0.0003, -0.0006])
    with pytest.raises(ValueError, match="two-sided"):
        costs.option(orders, 0.08)
    np.testing.assert_allclose(
        replace(costs, fill=Price.MARK, fee_base=Price.MARK).option(orders, 0.08)[1],
        [-0.0004, -0.0008],
    )


def test_hourly_exposure_and_net_settlement():
    data, decisions = run.fixture()
    data.spot_data["fund"] = 0.001
    for mode in (Funding.TARGET, Funding.PRIOR):
        book = backtest_inverse(data, decisions, STRADDLE, QUOTED, mode, usd=False, liquidate=True)
        x = book.hourly.xs("Short Straddle", level=1, axis=1)
        expected = x.hedge.shift(fill_value=0) if mode == Funding.PRIOR else x.hedge.copy()
        if mode == Funding.TARGET:
            expected.iloc[::168] = 0
        np.testing.assert_allclose(x.funding, -0.001 * expected, atol=1e-14)
        assert x.hedge.iloc[-1] == 0
        np.testing.assert_allclose(
            x.hedge_fee, -np.abs(np.diff(x.hedge, prepend=0)) * 0.0005, atol=1e-14
        )
        assert (book.positions.quantity == -book.positions.opening).all()
        book.hourly.iloc[3, book.hourly.columns.get_loc(("nav", "Short Straddle"))] += 0.01
        with pytest.raises(ArithmeticError):
            book.check()
    with pytest.raises(ValueError, match="clock"):
        hourly_rates(data.spot_data.fund.iloc[1:], data.spot_data.index)


def test_estimation_uses_prior_observation():
    data, orders = run.fixture()
    times = data.spot_data.index[:3]
    chain = data.chain_ts[lambda x: x.exchange_time.isin(times)].copy()
    chain.loc[chain.exchange_time == times[1], "mark_price"] = np.nan
    chain["mark_iv"] = np.where(chain.exchange_time == times[2], 0.8, 0.55)
    rows = observations(orders.iloc[:1], chain, data.spot_data.iloc[:3], ["ATM C"])
    assert rows.estimated.tolist() == [False, True, False]
    assert rows.source_time.iloc[1] == times[0] and rows.mark_iv.iloc[1] == 0.55
    with pytest.raises(ValueError, match="entry"):
        observations(orders.iloc[:1], chain.iloc[1:], data.spot_data.iloc[:3], ["ATM C"])


def test_offline_study():
    book, stats = run.offline()
    assert set(stats.index) == {"SIM", "Short Straddle"}
    assert stats.shape == (2, 9) and np.isfinite(stats).all().all()
    assert len(book.rolls) == 60 and len(book.hourly) == 10081
    book.check()
    from papers.crypto_options_qf_2024.replication.comparison import EXAMPLE, read_bundle
    from papers.crypto_options_qf_2024.replication.trace import instructions
    from vol_trading_strats.backtest.inverse import FLOWS

    saved = read_bundle(EXAMPLE)["archive_check.csv"].loc[3, "SIM"]
    pd.testing.assert_frame_equal(stats.rename_axis("series"), saved, atol=1e-10, rtol=1e-10)
    data, orders = run.fixture()
    model = instructions(orders, data.chain_ts, STRADDLE, "fixture")
    assert len(model) == 120 and model.ratio.eq(-1).all()
    assert model.entry.eq(model.source_time).all()
    assert "quantity" not in model and "fill" not in model
    for key in FLOWS:
        np.testing.assert_allclose(
            book.hourly[key].sum().iloc[0], book.rolls[key].sum(), atol=1e-12
        )
    assert book.hourly.entry_vs_mark.eq(0).all().all()
    assert (book.rolls.option_fee < 0).all() and (book.rolls.hedge_fee < 0).all()


def test_net_orders_and_source_clock():
    data, orders = run.fixture()
    orders["other"] = orders["ATM C"]
    legs = {"Short Straddle": {"ATM C": -2, "other": 1, "ATM P": -1}}

    def trade(strategy):
        return backtest_inverse(
            data, orders, strategy, QUOTED, Funding.TARGET, usd=False, liquidate=True
        )

    pd.testing.assert_frame_equal(trade(legs).hourly, trade(STRADDLE).hourly)
    data.chain_ts.loc[0, "source_time"] += pd.Timedelta(hours=1)
    with pytest.raises(ValueError, match="Invalid observation"):
        trade(STRADDLE)
