"""Layer-one research views and independent layer-two account instructions."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from option_chain_analytics import OptionsDataDFs

import vol_trading_strats as ss
from tests.monthly_fixture import (
    VIX_MONTHLY_ATM_CALL_SHORT,
    generate_vix_monthly_atm_call_model_log,
)
from tests.backtest.equity_settlement_test import _equity_eod_options_data, _vix_eod_options_data
from tests.inverse_case import (
    END,
    OPEN,
    PERIOD,
    ROLL,
    SPEC,
    STRAT,
    H,
    canonical,
    panel,
    run_account,
)
from tests.test_long_calls import _chain, _study
from vol_trading_strats.backtest.account_report_data import (
    AccountSpecs,
    DeltaHedging,
    PortfolioSizing,
)
from vol_trading_strats.backtest.backtest_account_portfolio import backtest_account_portfolio
from vol_trading_strats.backtest.generate_model_portfolio import generate_model_portfolio
from vol_trading_strats.backtest.long_calls import LongCallResults
from vol_trading_strats.backtest.settlement import (
    OptionSettlementPolicy,
    prepare_options_data_for_backtest,
)
from vol_trading_strats.backtest.strategies_config import BenchmarkOptionStrategy

COLUMNS = ["timestamp", "log_type_model", "trade_id", "contract", "allocated_size"]
CLOCK = pd.date_range(OPEN - 8 * H, END, freq="h")
CRYPTO = OptionSettlementPolicy.CRYPTO_EXPIRY_MARK


def test_views_keep_long_call_compatibility_and_point_in_time_ids():
    chain = _chain()
    result = _study(chain)
    assert type(result) is ss.StrategyResults is ss.LongCallResults is LongCallResults
    assert tuple(COLUMNS) == ss.MODEL_PORTFOLIO_COLUMNS
    assert list(result.model_portfolio) == COLUMNS
    assert result.opportunities.package_id.is_unique
    legs = result.portfolio_options
    assert legs.target_delta.tolist() == [0.30, 0.30]
    assert legs.delta.tolist() == [0.31, 0.26]
    assert legs.ratio.tolist() == [1.0, 1.0]
    assert legs.trade_id.tolist() == ["LC1", "LC2"]
    cutoff = chain.exchange_time.min() + pd.Timedelta(days=16)
    early = _study(chain.loc[chain.exchange_time <= cutoff].sample(frac=1, random_state=5))
    assert early.contracts == result.contracts[:1]
    assert early.portfolio_options.package_id.tolist() == legs.package_id.tolist()[:1]
    assert early.summary.open.sum() == early.summary.unresolved.sum() > 0
    assert early.summary.missing_exit.sum() == 0
    remove = (chain.contract == "narrow") & (chain.exchange_time == legs.exit_time.iloc[0])
    missing = _study(chain.loc[~remove])
    assert missing.summary.missing_exit.sum() == missing.summary.unresolved.sum() > 0


def hand_events():
    # Independent of SS selection and of the account's internal log format.
    return pd.DataFrame(
        [
            (OPEN, "add", "p1", "BTC-20240112-P-100", -1.0),
            (OPEN, "add", "c1", "BTC-20240112-C-100", -1.0),
            (ROLL, "close", "p1", "BTC-20240112-P-100", -1.0),
            (ROLL, "close", "c1", "BTC-20240112-C-100", -1.0),
            (ROLL, "add", "p2", "BTC-20240119-P-100", -1.0),
            (ROLL, "add", "c2", "BTC-20240119-C-100", -1.0),
            (END, "close", "p2", "BTC-20240119-P-100", -1.0),
            (END, "close", "c2", "BTC-20240119-C-100", -1.0),
        ],
        columns=COLUMNS,
    )


@pytest.fixture(scope="module")
def data():
    return panel()


def replay(data, events, **kwargs):
    return backtest_account_portfolio(
        data,
        events,
        SPEC,
        STRAT,
        PERIOD,
        account_portfolio_event_freq="h",
        hour_offset=None,
        use_forward_delta=True,
        **kwargs,
    )


def validate(data, events, clock=CLOCK):
    return ss.validate_model_portfolio(
        events, data=data, account_clock=clock, settlement_policy=CRYPTO
    )


def test_eight_independent_events_match_canonical_trades_and_all_345_nav(data):
    events = hand_events()
    report = replay(data, events, record_account_portfolio_history_log=True)
    generated = run_account(data)
    pd.testing.assert_frame_equal(events, hand_events())
    fixture = Path(__file__).parent / "fixtures"
    expected = {n: (fixture / f"{n}.csv").read_text() for n in ("trades", "nav")}
    assert canonical(report) == canonical(generated) == expected
    assert len(report.pnl_coin) == 345
    pd.testing.assert_series_equal(
        report.pnl_coin.portfolio_nav, generated.pnl_coin.portfolio_nav, check_exact=True
    )
    audit = report.model_event_log
    pd.testing.assert_frame_equal(audit[COLUMNS], events, check_exact=True)
    assert len(audit) == len(generated.model_event_log) == 8
    assert audit.status.eq("executed").all()
    assert audit.num_contracts.eq(-1000.0).all()


@pytest.mark.parametrize(
    "row, column, value, reason",
    [
        (7, "timestamp", END - H / 2, "Off-grid"),
        (7, "trade_id", "unknown", "Unmatched close"),
        (6, "timestamp", END - 2 * H, "Missing current option quote"),
        (7, "allocated_size", -0.4, "whole lot"),
        (7, "allocated_size", +1.0, "whole lot"),
        (0, "timestamp", CLOCK[0], "opening NAV"),
        (1, "trade_id", "p1", "Duplicate trade_id"),
        (4, "trade_id", "p1", "Duplicate trade_id"),
        (2, "contract", "BTC-20240112-C-100", "Close contract"),
        (0, "allocated_size", np.nan, "finite"),
        (0, "allocated_size", 0.0, "nonzero"),
        (1, "contract", "", "contract"),
        (0, "log_type_model", "reduce", "Unsupported action"),
    ],
)
def test_bad_request_rejects_entire_batch_before_first_fill(data, row, column, value, reason):
    events = hand_events()
    events.loc[row, column] = value
    fills = []
    with pytest.raises(ss.ModelPortfolioError, match=reason) as error:
        replay(data, events, entry_log=fills)
    assert not fills
    assert len(error.value.rejections) == len(events)
    assert error.value.rejections.status.eq("rejected").all()


def test_clock_lifecycle_and_schema(data):
    events = hand_events()
    for bad, reason in [
        (events.drop(columns="contract"), "Missing model columns"),
        (events.assign(exit_mark=10.0), "Unsupported model columns"),
        (events.assign(timestamp=events.timestamp.dt.tz_localize(None)), "timezone-aware"),
        (events.assign(leg_id="put"), "Package instructions"),
        (events.assign(source_timestamp=events.timestamp + H), "Future"),
        (events.assign(quote_time=events.timestamp - H), "Stale"),
        (events.iloc[::-1], "chronological"),
        (events.iloc[:-1], "Missing close"),
        (events.assign(timestamp=OPEN), "Unmatched close"),
    ]:
        with pytest.raises(ss.ModelPortfolioError, match=reason):
            validate(data, bad)
    for bad_clock in (CLOCK.tz_localize(None), CLOCK[::-1], CLOCK[:0], CLOCK.insert(0, CLOCK[0])):
        with pytest.raises(ss.ModelPortfolioError, match="account clock"):
            validate(data, events, bad_clock)
    assert validate(data, events.iloc[:0]).empty


def test_close_before_add_holds_and_audit_metadata(data):
    events = hand_events()
    events["timestamp"] = events.timestamp.dt.tz_convert("Europe/Zurich")
    events["source_timestamp"] = events.timestamp - H
    events["reason_code"] = "weekly"
    held = events.iloc[[0]].assign(log_type_model="hold", timestamp=OPEN + H)
    mixed = pd.concat([events.iloc[[0, 1, 4, 5, 2, 3, 6, 7]], held])
    audit = replay(data, mixed).model_event_log
    pd.testing.assert_frame_equal(audit[COLUMNS], hand_events())
    assert audit.reason_code.eq("weekly").all()
    assert audit.source_timestamp.eq(audit.timestamp - H).all()


@pytest.mark.parametrize("problem", ["missing", "duplicate", "future", "stale", "invalid"])
def test_current_quote_required_for_actions_even_with_hold_carry(data, problem):
    chain = data.chain_ts.copy()
    target = (chain.exchange_time == END) & (chain.contract == "BTC-20240119-C-100")
    assert target.sum() == 1
    if problem == "missing":
        chain = chain.loc[~target]
    elif problem == "duplicate":
        chain = pd.concat([chain, chain.loc[target]])
    elif problem == "invalid":
        chain.loc[target, "mark_price"] = np.nan
    else:
        chain["quote_time"] = chain.exchange_time
        chain.loc[target, "quote_time"] = END + H if problem == "future" else END - H
    changed = OptionsDataDFs(
        chain_ts=chain.reset_index(drop=True), spot_data=data.spot_data, ticker="BTC"
    )
    with pytest.raises(ss.ModelPortfolioError, match=problem.capitalize()):
        replay(changed, hand_events(), max_stale_option_sessions=1)


def test_concurrent_lots_in_same_ticker_close_independently(data):
    ticker = "BTC-20240112-C-100"
    events = pd.DataFrame(
        [
            (OPEN, "add", "short", ticker, -1.0),
            (OPEN, "add", "long", ticker, 2.0),
            (OPEN + H, "close", "short", ticker, -1.0),
            (ROLL, "close", "long", ticker, 2.0),
        ],
        columns=COLUMNS,
    )
    report = replay(data, events)
    assert report.model_event_log.trade_id.tolist() == events.trade_id.tolist()
    assert report.model_event_log.num_contracts.tolist() == [-1000, 2000, -1000, 2000]
    assert report.last_portfolio.empty
    assert report.pnl_coin.cum_option_total_pnl.loc[ROLL] == pytest.approx(-120.9)


def test_source_clock_in_long_call_screen():
    chain = _chain()
    with pytest.raises(ValueError, match="Future"):
        _study(chain.assign(source_timestamp=chain.exchange_time + H))
    with pytest.raises(ValueError, match="Stale"):
        _study(chain.assign(quote_time=chain.exchange_time - H))


def test_package_projection_and_repeat_ticker_identity(data):
    opportunities = pd.DataFrame(
        {
            "entry_time": [OPEN, ROLL],
            "exit_time": [ROLL, END],
            "package_id": ["jan1", "jan2"],
            "selected": True,
            "status": "closed",
        }
    )
    legs = pd.DataFrame(
        {
            "package_id": ["jan1", "jan1", "jan2", "jan2"],
            "leg_id": ["put", "call", "put", "call"],
            "contract": ["BTC-20240119-P-100", "BTC-20240119-C-100"] * 2,
            "ratio": [-1.0, 2.0] * 2,
        }
    )
    results = ss.StrategyResults(pd.DataFrame(), opportunities, leg_details=legs)
    assert results.contracts == legs.contract.tolist()
    events = results.model_portfolio
    assert list(events) == COLUMNS + ["package_id", "leg_id", "roll_id"]
    assert events.trade_id.nunique() == 4
    assert events.roll_id.tolist() == [1] * 4 + [2] * 4
    assert events.allocated_size.tolist() == [-1.0, 2.0] * 4
    audit = replay(data, events).model_event_log
    pd.testing.assert_frame_equal(audit[events.columns], events)
    events.loc[1, "leg_id"] = "put"
    with pytest.raises(ss.ModelPortfolioError, match="Duplicate leg_id"):
        validate(data, events)


@pytest.mark.parametrize("index", [True, False], ids=["external-vix", "equity-expiry"])
def test_five_columns_replay_eod_without_private_reference_fields(index):
    if index:
        policy = OptionSettlementPolicy.US_INDEX_OPTION_MARK
        strategy = VIX_MONTHLY_ATM_CALL_SHORT
        data = prepare_options_data_for_backtest(_vix_eod_options_data(), settlement_policy=policy)
        legacy = generate_vix_monthly_atm_call_model_log(data)
    else:
        policy = OptionSettlementPolicy.US_EQUITY_CASH
        strategy = BenchmarkOptionStrategy.ATM_STRADDLE_SHORT
        data = prepare_options_data_for_backtest(
            _equity_eod_options_data(), settlement_policy=policy
        )
        legacy = generate_model_portfolio(
            data,
            data.get_start_end_date(),
            strategy,
            is_apply_open_interest_filter=False,
            portfolio_event_freq="B",
            hour_offset=23,
            is_apply_checks=False,
        )
    spec = AccountSpecs(
        initial_deposit_usd=1_000_000.0,
        trade_level_usd=100_000.0,
        portfolio_sizing=PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
        delta_hedging=DeltaHedging.NONE if index else DeltaHedging.DYNAMIC,
    )

    def account(log):
        return backtest_account_portfolio(
            data,
            log,
            spec,
            strategy,
            data.get_start_end_date(),
            account_portfolio_event_freq="B",
            hour_offset=23,
            settlement_policy=policy,
        )

    flat = legacy.loc[legacy.log_type_model != "hold", COLUMNS]
    actual = account(flat)
    expected = account(legacy)
    pd.testing.assert_frame_equal(actual.pnl_usd, expected.pnl_usd, check_exact=True)
    assert np.isfinite(actual.pnl_usd.to_numpy()).all()
    assert len(actual.model_event_log) == len(flat)
    assert actual.model_event_log.status.eq("executed").all()
    if index:
        assert flat.log_type_model.value_counts().to_dict() == {"add": 3, "close": 2}
    else:
        early = flat.copy()
        first = early.loc[early.log_type_model == "close", "timestamp"].min()
        early.loc[early.timestamp == first, "timestamp"] = first - pd.Timedelta(days=1)
        with pytest.raises(ss.ModelPortfolioError, match="expiry session"):
            account(early)
        data.spot_data = data.spot_data.drop(index=first)
        with pytest.raises(ss.ModelPortfolioError, match="settlement spot"):
            account(flat)
