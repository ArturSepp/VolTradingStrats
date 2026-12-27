from __future__ import annotations

import numpy as np
import pandas as pd
from option_chain_analytics import SliceColumn, generate_simulated_options_data

from vol_trading_strats.backtest.account_report_data import (
    AccountSpecs,
    DeltaHedging,
    DeltaType,
    PortfolioSizing,
)
from vol_trading_strats.backtest.backtest_account_portfolio import (
    backtest_account_portfolio,
    evaluate_portfolio_pnl,
)
from vol_trading_strats.backtest.generate_model_portfolio import (
    LogType,
    generate_model_portfolio,
)
from vol_trading_strats.backtest.settlement import (
    OptionSettlementPolicy,
    evaluate_cash_intrinsic_settlement,
    prepare_options_data_for_backtest,
)
from vol_trading_strats.backtest.strategies_config import BenchmarkOptionStrategy
from tests.monthly_fixture import (
    VIX_MONTHLY_ATM_CALL_SHORT,
    generate_vix_monthly_atm_call_model_log,
)


def _equity_eod_options_data():
    value_times = pd.bdate_range(
        '2024-01-01',
        '2024-01-19',
        tz='UTC',
    ) + pd.Timedelta(hours=21, minutes=15)
    expiries = pd.DatetimeIndex(
        [
            pd.Timestamp('2024-01-12 20:00:00+00:00'),
            pd.Timestamp('2024-01-19 20:00:00+00:00'),
            pd.Timestamp('2024-01-26 20:00:00+00:00'),
        ]
    )
    raw = generate_simulated_options_data(
        ticker='DEMO',
        value_times=value_times,
        expiries=expiries,
        spot_prices=np.linspace(100.0, 110.0, len(value_times)),
        contract_size=100.0,
    )
    raw.chain_ts[SliceColumn.OPEN_INTEREST.value] = np.nan
    raw.spot_data.index = raw.spot_data.index - pd.Timedelta(minutes=5)
    return raw


def _vix_eod_options_data():
    value_times = pd.bdate_range(
        '2024-01-02',
        '2024-03-19',
        tz='UTC',
    ) + pd.Timedelta(hours=21, minutes=15)
    expiries = pd.DatetimeIndex(
        [
            pd.Timestamp('2024-01-17 14:30:00+00:00'),
            pd.Timestamp('2024-02-14 14:30:00+00:00'),
            pd.Timestamp('2024-03-20 13:30:00+00:00'),
            pd.Timestamp('2024-04-17 13:30:00+00:00'),
        ]
    )
    raw = generate_simulated_options_data(
        ticker='VIX',
        value_times=value_times,
        expiries=expiries,
        spot_prices=np.linspace(14.0, 18.0, len(value_times)),
        contract_size=100.0,
    )
    raw.chain_ts = raw.chain_ts.loc[
        pd.to_datetime(raw.chain_ts[SliceColumn.EXPIRY.value], utc=True)
        > pd.to_datetime(raw.chain_ts[SliceColumn.EXCHANGE_TIME.value], utc=True)
    ].reset_index(drop=True)
    raw.chain_ts[SliceColumn.OPEN_INTEREST.value] = np.nan
    raw.spot_data.index = raw.spot_data.index - pd.Timedelta(minutes=5)
    return raw


def test_us_equity_eod_alignment_never_precedes_source_reports() -> None:
    raw = _equity_eod_options_data()
    source_option_max = raw.get_timeindex().max()
    source_spot_max = raw.spot_data.index.max()

    aligned = prepare_options_data_for_backtest(
        raw,
        settlement_policy=OptionSettlementPolicy.US_EQUITY_CASH,
    )

    assert aligned.get_timeindex().max().hour == 23
    assert aligned.get_timeindex().max() >= source_option_max
    assert aligned.spot_data.index.max() >= source_spot_max
    assert aligned.get_timeindex().equals(aligned.spot_data.index)


def test_us_equity_cash_settlement_applies_contract_size() -> None:
    portfolio = pd.DataFrame(
        [
            {
                'contract_data': {
                    SliceColumn.STRIKE.value: 100.0,
                    SliceColumn.OPTION_TYPE.value: 'C',
                    SliceColumn.CONTRACT_SIZE.value: 100.0,
                },
                'num_contracts': -2.0,
                'execution_price_usd': 3.0,
            }
        ]
    )

    _, usd_value, _, usd_pnl = evaluate_cash_intrinsic_settlement(
        portfolio,
        spot_price=110.0,
    )

    assert usd_value == -2000.0
    assert usd_pnl == -1400.0


def test_vix_monthly_call_uses_quote_closes_before_soq() -> None:
    options_data = prepare_options_data_for_backtest(
        _vix_eod_options_data(),
        settlement_policy=OptionSettlementPolicy.US_INDEX_OPTION_MARK,
    )
    model_log = generate_vix_monthly_atm_call_model_log(options_data)
    add_rows = model_log.loc[model_log['log_type_model'].eq(LogType.ADD.value)]
    close_rows = model_log.loc[model_log['log_type_model'].eq(LogType.CLOSE.value)]

    assert len(add_rows.index) == 3
    assert len(close_rows.index) == 2
    assert set(
        contract_data[SliceColumn.OPTION_TYPE.value]
        for contract_data in add_rows['contract_data']
    ) == {'C'}
    assert np.all(add_rows['allocated_size'] < 0.0)
    assert all(
        timestamp < pd.Timestamp(contract_data[SliceColumn.EXPIRY.value])
        for timestamp, contract_data in zip(
            close_rows['timestamp'], close_rows['contract_data']
        )
    )

    first_contract = str(add_rows.iloc[0]['contract'])
    missing_time = pd.Timestamp('2024-01-23 23:00:00+00:00')
    missing_mark = (
        options_data.chain_ts[SliceColumn.CONTRACT.value].eq(first_contract)
        & pd.to_datetime(
            options_data.chain_ts[SliceColumn.EXCHANGE_TIME.value], utc=True
        ).eq(missing_time)
    )
    assert missing_mark.any()
    options_data.chain_ts = options_data.chain_ts.loc[~missing_mark].reset_index(drop=True)

    report = backtest_account_portfolio(
        options_data_dfs=options_data,
        model_portfolio_history_log=model_log,
        account_specs=AccountSpecs(
            initial_deposit_usd=1_000_000.0,
            trade_level_usd=100_000.0,
            portfolio_sizing=PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
            delta_hedging=DeltaHedging.NONE,
            delta_type=DeltaType.MARKED,
        ),
        option_strategy=VIX_MONTHLY_ATM_CALL_SHORT,
        time_period=options_data.get_start_end_date(),
        account_portfolio_event_freq='B',
        hour_offset=23,
        settlement_policy=OptionSettlementPolicy.US_INDEX_OPTION_MARK,
        max_stale_option_sessions=1,
    )

    assert not OptionSettlementPolicy.US_INDEX_OPTION_MARK.uses_cash_intrinsic_settlement
    assert OptionSettlementPolicy.US_INDEX_OPTION_MARK.uses_contract_size
    assert np.isfinite(report.pnl_usd.to_numpy()).all()
    assert report.pnl_usd['cum_option_realised_pnl'].abs().max() > 0.0


def test_default_crypto_policy_preserves_legacy_unit_accounting() -> None:
    valuation_data = pd.DataFrame(
        {
            SliceColumn.MARK_PRICE.value: [0.20],
            SliceColumn.USD_MULTIPLIER.value: [100.0],
            SliceColumn.CONTRACT_SIZE.value: [999.0],
        },
        index=['BTC-OPTION'],
    )
    portfolio = pd.DataFrame(
        {
            'contract': ['BTC-OPTION'],
            'num_contracts': [2.0],
            'execution_price_coin': [0.10],
            'execution_price_usd': [10.0],
        }
    )

    _, _, pnl_coin, pnl_usd = evaluate_portfolio_pnl(
        valuation_data=valuation_data,
        portfolio=portfolio,
        value_time=pd.Timestamp('2024-01-01 08:00:00+00:00'),
    )

    assert pnl_coin == 0.20
    assert pnl_usd == 20.0


def test_us_equity_policy_runs_weekly_oca_backtest_through_cash_expiry() -> None:
    options_data = prepare_options_data_for_backtest(
        _equity_eod_options_data(),
        settlement_policy=OptionSettlementPolicy.US_EQUITY_CASH,
    )
    time_period = options_data.get_start_end_date()
    strategy = BenchmarkOptionStrategy.ATM_STRADDLE_SHORT
    model_log = generate_model_portfolio(
        options_data_dfs=options_data,
        time_period=time_period,
        option_strategy=strategy,
        is_apply_open_interest_filter=False,
        portfolio_event_freq='B',
        hour_offset=23,
        is_apply_checks=False,
    )
    account_specs = AccountSpecs(
        initial_deposit_usd=1_000_000.0,
        trade_level_usd=100_000.0,
        portfolio_sizing=PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
        delta_hedging=DeltaHedging.DYNAMIC,
        delta_type=DeltaType.MARKED,
    )

    report = backtest_account_portfolio(
        options_data_dfs=options_data,
        model_portfolio_history_log=model_log,
        account_specs=account_specs,
        option_strategy=strategy,
        time_period=time_period,
        account_portfolio_event_freq='B',
        hour_offset=23,
        record_account_portfolio_history_log=True,
        settlement_policy=OptionSettlementPolicy.US_EQUITY_CASH,
    )

    assert LogType.CLOSE.value in set(model_log['log_type_model'])
    assert np.isfinite(report.pnl_usd.to_numpy()).all()
    assert report.pnl_usd['cum_option_realised_pnl'].abs().max() > 0.0
    account_log = report.get_account_portfolio_history_log()
    first_add = account_log.loc[
        account_log['log_type_account'].eq(LogType.ADD_ACCOUNT.value)
    ].iloc[0]
    assert abs(first_add['num_contracts']) < 20.0
