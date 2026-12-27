"""Offline tutorial contracts, checked against raw quotes and independent cash flows."""

import hashlib
import runpy
import socket
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

import vol_trading_strats as ss
from examples import execution_sensitivity as costs
from examples import first_success, inverse_straddles, multi_leg, replay_portfolio
from papers.inverse_options_qf_2023.replication import run
from vol_trading_strats.synthetic import call_panel, inverse_panel


@pytest.fixture(scope="module", autouse=True)
def offline():
    def reject(*args, **kwargs):
        raise AssertionError("An offline example attempted to use the network")

    with pytest.MonkeyPatch.context() as patch:
        for name in (
            "SIGMA_STRATS_SETTINGS",
            "SS_ARCHIVE_ROOT",
            "SS_TARDIS_ROOT",
            "SS_REFERENCE_ROOT",
        ):
            patch.delenv(name, raising=False)
        patch.setattr(socket.socket, "connect", reject)
        patch.setattr(socket, "getaddrinfo", reject)
        yield


@pytest.mark.parametrize(
    "module", [first_success, multi_leg, replay_portfolio, costs, inverse_straddles]
)
def test_import_does_not_run_tutorial(module, capsys, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    ns = runpy.run_path(str(Path(module.__file__).resolve()))
    assert callable(ns["run_local"])
    assert list(ns["Locals"])
    assert capsys.readouterr() == ("", "")
    assert not list(tmp_path.iterdir())


def test_long_calls_match_independent_model_and_both_complete_nav_paths():
    data = call_panel()
    study = first_success.screen(data)
    model = replay_portfolio.independent_calls()
    assert len(study.opportunities) == study.summary.opportunities.sum() == 98
    assert study.opportunities.entry_time.duplicated().any()
    assert len(study.portfolio_options) == study.opportunities.selected.sum() == 3
    assert study.contracts == model.loc[model.log_type_model.eq("add"), "contract"].tolist()
    assert len(model) == 6
    pd.testing.assert_frame_equal(study.model_portfolio, model, check_exact=True)
    accounts = replay_portfolio.call_accounts()
    paths = []
    for size, report in accounts.items():
        report.check_accounting()
        pd.testing.assert_frame_equal(report.model_event_log[list(model)], model, check_exact=True)
        paths.append(report.pnl_usd.portfolio_nav.to_numpy() - 100_000)
        # Mark the three tickets independently from observation through exit.
        expected = pd.Series(0.0, index=data.spot_data.index)
        for _, pair in model.groupby("trade_id"):
            start, end = pair.timestamp
            quotes = data.chain_ts.loc[data.chain_ts.contract.eq(pair.contract.iloc[0])].set_index(
                "exchange_time"
            )
            assert end < quotes.expiry.iloc[0]
            shares = size / data.spot_data.loc[start, "close"]
            marks = quotes.mark_price.loc[start:end]
            expected.loc[start:end] += shares * (marks - marks.loc[start])
            expected.loc[expected.index > end] += shares * (marks.loc[end] - marks.loc[start])
        np.testing.assert_allclose(paths[-1], expected, rtol=0, atol=1e-9)
    np.testing.assert_allclose(paths[1], 2 * paths[0], rtol=0, atol=1e-9)
    assert [round(100_000 + x[-1], 2) for x in paths] == [99862.25, 99724.50]


def test_linked_and_independent_legs():
    preset, linked, custom = multi_leg.strategies(multi_leg.market())
    for name in ("summary", "opportunities", "portfolio_options", "model_portfolio", "rejections"):
        pd.testing.assert_frame_equal(
            getattr(preset, name), getattr(linked, name), check_exact=True
        )
    assert preset.contracts == linked.contracts
    assert linked.portfolio_options.strike.tolist() == [100, 100]
    assert linked.portfolio_options.ratio.tolist() == [-1, -1]
    assert custom.portfolio_options.strike.tolist() == [95, 105]
    assert custom.model_portfolio.allocated_size.tolist() == [-1, 2, -1, 2]
    assert custom.rejections.reason.tolist() == ["no_eligible_quote_leg_2"]
    assert custom.rejections.entry_time.iloc[0] < custom.model_portfolio.timestamp.min()


def test_cash_equity_hedge_turnover_intrinsic_and_nav():
    data = replay_portfolio.equity_market()
    assert len(data.chain_ts) == 380 and len(data.spot_data) == 15
    accounts = replay_portfolio.equity_accounts(data)
    events = accounts["NONE"].model_event_log
    pd.testing.assert_frame_equal(events, accounts["DYNAMIC"].model_event_log, check_exact=True)
    assert len(events) == 10 and events.contract_multiplier.eq(100).all()
    for report in accounts.values():
        report.check_accounting()
        history = report.get_account_portfolio_history_log()
        assert len(history) == 32
        assert history.log_type_account.value_counts().to_dict() == {
            "add_account": 6,
            "hold_account": 22,
            "close_account": 4,
        }
        assert len(report.last_portfolio) == 2

    # Independently finance options and stock trades. No option quote at
    # expiry is needed to cash settle against the current underlying.
    held = {}
    option_cash = 1_000_000.0
    stock_cash = stock = 0.0
    changes = []
    for t, spot in data.spot_data.close.items():
        quotes = data.chain_ts.loc[data.chain_ts.exchange_time.eq(t)].set_index("contract")
        for row in events.loc[events.timestamp.eq(t)].itertuples():
            if row.log_type_model == "add":
                q = quotes.loc[row.contract]
                units = -100_000 / spot
                assert row.num_contracts == pytest.approx(units / 100)
                held[row.trade_id] = (row.contract, units, q)
                option_cash -= units * q.mark_price
            else:
                _, units, q = held.pop(row.trade_id)
                assert t == data.spot_data.index[data.spot_data.index.searchsorted(q.expiry)]
                sign = 1 if q.optiontype == "C" else -1
                intrinsic = max(sign * (spot - q.strike), 0.0)
                assert row.fill_price == pytest.approx(intrinsic)
                option_cash += units * intrinsic
        value = sum(units * quotes.at[ticker, "mark_price"] for ticker, units, _ in held.values())
        target = -sum(units * quotes.at[ticker, "delta"] for ticker, units, _ in held.values())
        changes.append(target - stock)
        stock_cash -= (target - stock) * spot
        stock = target
        for label, extra in (("NONE", 0.0), ("DYNAMIC", stock_cash + stock * spot)):
            nav = accounts[label].pnl_usd.at[t, "portfolio_nav"]
            assert nav == pytest.approx(option_cash + value + extra, abs=1e-8)
    assert np.count_nonzero(changes) == 11
    np.testing.assert_allclose(
        accounts["DYNAMIC"].account_ledger.hedge_units.diff().fillna(0), changes, atol=1e-11
    )
    assert accounts["NONE"].account_ledger.hedge_units.eq(0).all()


@pytest.fixture(scope="module")
def inverse_results():
    data, orders = inverse_panel()
    return data, orders, *costs.compare(data, orders)


def test_fill_experiment_keeps_first_size_fee_basis_and_hedge_fixed(inverse_results):
    data, orders, fills, _ = inverse_results
    assert len(orders) == 60 and len(data.spot_data) == 10081
    quotes = data.chain_ts.loc[data.chain_ts.exchange_time.eq(orders.entry.iloc[0])].set_index(
        "contract"
    )
    mid = (quotes.bid_price + quotes.ask_price) / 2
    expected = {
        ss.Price.MARK: quotes.mark_price,
        ss.Price.MID: mid,
        ss.Price.SIDE: quotes.bid_price,
    }
    hedge = (
        (quotes.delta - quotes.mark_price) * quotes.underlying_price
    ).sum() / data.spot_data.mark_price.iloc[0]
    table = costs.first_costs(fills)
    for rule, book in fills.items():
        book.check()
        tickets = book.positions.loc[book.positions.entry.eq(orders.entry.iloc[0])].set_index(
            "contract"
        )
        assert len(tickets) == 2 and tickets.quantity.eq(-1.0).all()
        np.testing.assert_allclose(
            tickets.fill, expected[rule].reindex(tickets.index), atol=1e-14, rtol=0
        )
        x = book.hourly.xs("Short Straddle", level=1, axis=1)
        assert x.hedge.iloc[0] == pytest.approx(hedge, abs=1e-14)
        row = table.loc[rule.name]
        loss = (quotes.mark_price - expected[rule]).sum()
        np.testing.assert_allclose(
            row[["shortfall", "option fee", "hedge fee"]],
            np.array([loss, mid.sum() * 0.005, abs(hedge) * 0.0005]) * 1e4,
            atol=1e-10,
            rtol=0,
        )
        assert row["three costs"] == pytest.approx(row.iloc[:3].sum(), abs=1e-10)
        residual = (
            x.nav
            - x.opening
            - x[
                [
                    "option",
                    "entry_vs_mark",
                    "option_fee",
                    "perp",
                    "execution",
                    "hedge_fee",
                    "funding",
                ]
            ].sum(axis=1)
        )
        assert residual.abs().max() < 1e-12
    assert table.shortfall.round(2).tolist() == [0.0, 6.07, 24.29]
    assert table["option fee"].round(2).eq(3.01).all()
    assert table["hedge fee"].round(2).eq(0.10).all()


def test_inverse_sizing_settlement_funding_and_qf_identity(inverse_results):
    data, orders, fills, accounts = inverse_results
    market = data.spot_data
    for name, book in accounts.items():
        x = book.hourly.xs("Short Straddle", level=1, axis=1)
        usd = name.startswith("USD")
        fx = market.index_price if usd else pd.Series(1.0, index=x.index)
        positions = book.positions
        sizes = positions.opening.to_numpy() / fx.reindex(positions.entry).to_numpy()
        np.testing.assert_allclose(positions.quantity, -sizes, atol=1e-13, rtol=0)
        prior = name.endswith("prior")
        exposure = x.hedge.shift(fill_value=0.0) if prior else x.hedge.copy()
        if not prior:
            # The opening seed has no accrued interval. At expiry the old book
            # is flat before the next hedge starts earning or paying funding.
            exposure.iloc[0] = 0.0
            exposure.loc[orders.expiry] = 0.0
        np.testing.assert_allclose(x.funding, -exposure * fx * market.fund, atol=1e-14, rtol=0)
        # At the first boundary, the old pair settles and the next one opens.
        # Entry slippage belongs to a different ledger column.
        t = orders.expiry.iloc[0]
        last = t - pd.Timedelta(hours=1)
        q = data.chain_ts.loc[data.chain_ts.exchange_time.eq(last)]
        final = abs(market.index_price[t] - q.strike.iloc[0]) / market.index_price[t]
        gross = sizes[0] * (fx[last] * q.mark_price.sum() - fx[t] * final)
        assert x.loc[t, "option"] == pytest.approx(gross, abs=1e-13)
    assert (
        accounts["coin / prior"].hourly.nav.iloc[-1, 0]
        != accounts["coin / target"].hourly.nav.iloc[-1, 0]
    )
    book, stats = run.offline()
    pd.testing.assert_frame_equal(book.hourly, fills[ss.Price.MARK].hourly, check_exact=True)
    pd.testing.assert_frame_equal(book.rolls, fills[ss.Price.MARK].rolls, check_exact=True)
    assert stats.shape == (2, 9) and np.isfinite(stats.to_numpy()).all()


def test_seeded_straddles_reuse_orders_and_reconcile_fees(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """One offline selection feeds four accounts, including the PP5 figure data."""
    with (
        patch.object(ss, "short_straddles", wraps=ss.short_straddles) as select,
        patch.object(ss, "inverse_orders", wraps=ss.inverse_orders) as translate,
        patch.object(ss, "backtest_inverse", wraps=ss.backtest_inverse) as replay,
    ):
        orders, realised, ledgers = inverse_straddles.calculate()
    assert capsys.readouterr() == ("", "")
    select.assert_called_once()
    translate.assert_called_once()
    assert select.call_args.kwargs == {"max_entry_dte": 7, "exit_dte": 0}
    assert replay.call_count == 4
    price = replay.call_args.args[0].spot_data.index_price
    assert len(price) == 10081
    assert len(orders) == 59
    assert orders.entry.tolist() == price.index[168:-1:168].tolist()
    assert orders.expiry.tolist() == price.index[336::168].tolist()
    changes = np.log(price / price.shift()).dropna()
    assert realised == pytest.approx(changes.std(ddof=1) * np.sqrt(8760), abs=1e-12)
    contracts = orders[["leg1", "leg2"]].to_numpy().ravel().tolist()
    # Pin all 118 contract IDs, including right and declared order, across builds.
    assert hashlib.sha256("\n".join(contracts).encode()).hexdigest() == (
        "37e784de94800980977fd5b71ca9f18a603cd9fe2c9675f72293822f32c16d38"
    )
    expected = {
        "Zero explicit fees": (0.0, 1.015159528355641),
        "1.5 bp": (0.00015, 0.8963548142147397),
        "3.5 bp": (0.00035, 0.8050709804020235),
        "5 bp": (0.00050, 0.7426359354367599),
    }
    assert list(ledgers) == list(expected)
    for (label, ledger), call in zip(ledgers.items(), replay.call_args_list, strict=True):
        rate, nav = expected[label]
        assert call.args[0] is replay.call_args.args[0] and call.args[1] is orders
        assert call.kwargs["books"] == {"Short Straddle": {"leg1": -1.0, "leg2": -1.0}}
        assert call.kwargs["funding"] is ss.Funding.TARGET
        assert call.kwargs["liquidate"] is True and call.kwargs["usd"] is False
        assert call.kwargs["costs"] == ss.Costs(
            ss.Price.MARK,
            ss.Price.MID,
            0.0,
            rate,
            underlying_rate=0.0003 if rate else 0.0,
            delivery_rate=0.00015 if rate else 0.0,
            premium_cap=0.125 if rate else None,
        )
        ledger.check()
        assert ledger.positions.contract.tolist() == contracts
        assert ledger.positions.entry.tolist() == orders.entry.repeat(2).tolist()
        assert ledger.positions.expiry.tolist() == orders.expiry.repeat(2).tolist()
        x = ledger.hourly.xs("Short Straddle", level=1, axis=1)
        assert x.index.equals(price.index)
        if rate == 0:
            assert x[["option_fee", "hedge_fee"]].eq(0).all().all()
            assert x.execution.abs().sum() > 0 and x.funding.abs().sum() > 0
        flows = [
            "option", "entry_vs_mark", "option_fee", "perp", "execution", "hedge_fee", "funding"
        ]
        assert abs(x[flows].sum().sum() - (x.nav.iloc[-1] - 1)) < 1e-12
        np.testing.assert_allclose(x.nav.iloc[-1], nav, rtol=1e-10, atol=1e-12)

    monkeypatch.setattr(inverse_straddles, "calculate", lambda: (orders, realised, ledgers))
    inverse_straddles.run_local(local=inverse_straddles.Locals.INVERSE_STRADDLES)
    assert capsys.readouterr().out == """One synthetic path | seed 0 | 59 weekly rolls of a short straddle
Index window UTC  2024-01-05 08:00 to 2025-02-28 08:00
First trade UTC   2024-01-12 08:00
Annual volatility | realised 54.8790% | implied 55.0000%
Cumulative flows in coin | 3.5 bp
  option             -0.159809555
  entry_vs_mark      +0.000000000
  option_fee         -0.039579759
  perp               +0.174011365
  execution          +0.000000000
  hedge_fee          -0.168796027
  funding            -0.000755043
Ending NAV in coin | initial NAV 1
  Zero explicit fees 1.015159528
  1.5 bp             0.896354814
  3.5 bp             0.805070980
  5 bp               0.742635935
"""
