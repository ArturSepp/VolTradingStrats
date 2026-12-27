"""Offline selection and SS account replay for the public long-call interface."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from option_chain_analytics import generate_simulated_options_data

import vol_trading_strats as ss
from vol_trading_strats.backtest.account_report_data import AccountSpecs, PortfolioSizing
from vol_trading_strats.backtest.backtest_account_portfolio import backtest_account_portfolio
from vol_trading_strats.backtest.settlement import OptionSettlementPolicy
from vol_trading_strats.backtest.strategies_config import GenericOptionStrategy


def _chain():
    day = pd.Timestamp("2024-01-02 23:00", tz="UTC")
    rows = []
    for step in [0, 1, 16, 31, 32, 51, 52]:
        for name, expiry, delta, bid, ask in [
            ("floor", 61, 0.30, 0.10, 0.80),
            ("wide", 61, 0.29, 1.00, 1.60),
            ("narrow", 61, 0.31, 1.00, 1.04),
            ("crossed", 61, 0.30, 1.20, 1.00),
            ("shorter", 46, 0.30, 1.00, 1.20),
            ("later", 81, 0.26, 1.00, 1.20),
            ("put", 61, -0.30, 1.00, 1.04),
        ]:
            if expiry <= step:
                continue
            rows.append(
                {
                    "exchange_time": day + pd.Timedelta(days=step),
                    "expiry": day + pd.Timedelta(days=expiry),
                    "contract": name,
                    "strike": 100.0,
                    "optiontype": "P" if name == "put" else "C",
                    "bid_price": bid,
                    "ask_price": ask,
                    "delta": delta,
                    "mark_price": 1.0 + step / 100,
                }
            )
    return pd.DataFrame(rows)


def _study(chain, **kwargs):
    return ss.long_calls(SimpleNamespace(chain_ts=chain), min_bid_ask=0.10, **kwargs)


def test_entry_and_exit_clock_and_portfolio_priority():
    chain = _chain()
    untouched = chain.copy(deep=True)
    r = _study(chain)
    pd.testing.assert_frame_equal(chain, untouched)
    assert set(r.opportunities.contract) == {"narrow", "shorter", "later"}
    # The 61-DTE option is eligible at 60. The short tenor's better delta
    # does not override portfolio tenor priority. Same-clock rolls close first.
    assert r.contracts == ["narrow", "later"]
    assert r.portfolio_options.entry_dte.tolist() == [60, 50]
    assert r.portfolio_options.mark_return.iloc[0] == pytest.approx(1.31 / 1.01 - 1)
    log = r.model_portfolio
    assert log.log_type_model.tolist() == ["add", "close", "add", "close"]
    assert log.timestamp.iloc[1] == log.timestamp.iloc[2]
    assert log.trade_id.tolist() == ["LC1", "LC1", "LC2", "LC2"]
    assert log.allocated_size.eq(1.0).all()
    assert r.summary.opportunities.sum() == len(r.opportunities) > 2
    assert r.summary.closed.sum() == len(r.opportunities)
    assert r.opportunities.entry_dte.between(31, 60).all()
    assert not {"exit_mark", "mark_return", "exit_time"}.intersection(log.columns)
    weekly = _study(chain.sample(frac=1, random_state=3), dte_interval=14)
    pd.testing.assert_frame_equal(log, weekly.model_portfolio)
    assert len(weekly.summary) < len(r.summary)


def test_delta_window_spread_and_filter_are_independent():
    x = _chain()
    assert _study(x, min_spread=0.1).contracts[0] == "wide"
    assert _study(x, max_spread=0.05).contracts == ["narrow"]
    assert _study(x, leg1_delta={"min": 0.29, "target": 0.29, "max": 0.31}).contracts == ["wide"]
    # No match is an empty, usable result with the usual schema.
    for panel in (x, x.loc[x.optiontype == "P"], x.iloc[:0]):
        result = _study(panel, leg1_delta={"min": 0.5, "target": 0.6, "max": 0.7})
        assert result.summary.empty and result.contracts == []
        assert result.model_portfolio.empty and "trade_id" in result.model_portfolio


def test_cutting_off_future_quotes_preserves_decisions_and_open_positions():
    x = _chain()
    full = _study(x)
    cutoff = x.exchange_time.min() + pd.Timedelta(days=16)
    partial = _study(x.loc[x.exchange_time <= cutoff])
    assert partial.contracts == ["narrow"]
    assert partial.portfolio_options.status.tolist() == ["open"]
    assert partial.portfolio_options.mark_return.isna().all()
    expected = full.model_portfolio.loc[lambda df: df.timestamp <= cutoff]
    pd.testing.assert_frame_equal(partial.model_portfolio, expected)
    assert partial.summary.closed.sum() < partial.summary.opportunities.sum()


def test_missing_exit_never_selects_an_alternative_with_hindsight():
    x = _chain()
    problem = (x.contract == "narrow") & (
        x.exchange_time == x.exchange_time.min() + pd.Timedelta(days=31)
    )
    r = _study(x.loc[~problem])
    assert r.contracts == ["narrow"]
    assert r.portfolio_options.status.tolist() == ["missing_exit"]
    assert r.portfolio_options.mark_return.isna().all()
    with pytest.raises(ValueError, match="Missing scheduled exit"):
        _ = r.model_portfolio


def test_invalid_parameters_and_duplicate_observations():
    x = _chain()
    for bad in (
        {"exit_dte": 60},
        {"exit_dte": -1},
        {"dte_interval": 0},
        {"leg1_delta": {"min": 0.2, "target": 0.5, "max": 0.4}},
        {"min_spread": 0.5, "max_spread": 0.4},
        {"max_spread": np.nan},
    ):
        with pytest.raises(ValueError):
            _study(x, **bad)
    with pytest.raises(ValueError, match="one quote"):
        _study(pd.concat([x, x.iloc[[1]]]))


def test_oca_calls_replay_at_two_account_sizes():
    times = pd.bdate_range("2024-01-02", "2024-03-29", tz="UTC") + pd.Timedelta(hours=23)
    data = generate_simulated_options_data(
        ticker="DEMO",
        value_times=times,
        expiries=pd.date_range("2024-02-16 23:00", periods=5, freq="2W-FRI", tz="UTC"),
        spot_prices=100 + 2 * np.sin(np.arange(len(times)) / 7),
        strike_multipliers=np.arange(96, 113, 2) / 100,
    )
    r = ss.long_calls(
        data,
        max_entry_dte=60,
        exit_dte=30,
        dte_interval=7,
        leg1_delta={"target": 0.30, "min": 0.20, "max": 0.40},
        min_bid_ask=0.10,
    )
    log = r.model_portfolio
    assert len(log) == 6 and r.contracts == [
        "DEMO-20240301-C-106",
        "DEMO-20240329-C-106",
        "DEMO-20240412-C-104",
    ]
    paths = []
    for size in (10_000.0, 20_000.0):
        account = backtest_account_portfolio(
            data,
            log,
            AccountSpecs(
                initial_deposit_usd=100_000.0,
                trade_level_usd=size,
                portfolio_sizing=PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
            ),
            GenericOptionStrategy(
                name="Long calls",
                option_types=("C",),
                leg_names=("Call",),
                sizes=(1.0,),
                deltas=(0.30,),
            ),
            data.get_start_end_date(),
            account_portfolio_event_freq="B",
            hour_offset=23,
            record_account_portfolio_history_log=True,
            settlement_policy=OptionSettlementPolicy.US_INDEX_OPTION_MARK,
        )
        actual = account.get_account_portfolio_history_log()
        for event in ("add", "close"):
            filled = actual.loc[actual.log_type_account == event + "_account"]
            assert filled.contract.tolist() == r.contracts
            assert (
                filled.timestamp.tolist()
                == log.loc[log.log_type_model == event, "timestamp"].tolist()
            )
        assert account.last_portfolio.empty
        pnl = account.pnl_usd.portfolio_nav - 100_000.0
        trades = r.portfolio_options
        spots = data.spot_data["close"].reindex(trades.entry_time).to_numpy()
        expected = ((trades.exit_mark - trades.entry_mark) * size / spots).sum()
        assert pnl.iloc[-1] == pytest.approx(expected)
        paths.append(pnl)
    np.testing.assert_allclose(paths[1], 2 * paths[0], atol=1e-9)
