"""
create data object with options time series data
"""
from __future__ import annotations

# package
import logging

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from typing import List, Optional, Tuple
from enum import Enum
import qis
from qis import TimePeriod
from vol_trading_strats.backtest.diagnostics import timer

# chain analytics
from option_chain_analytics import (
    NearestStrikeOnGrid,
    StrikeSelection,
    OptionsDataDFs,
    compute_time_to_maturity,
    create_chain_at_time,
)
from option_chain_analytics.option_chain import find_contract_from_strike_or_delta, SliceColumn
from option_chain_analytics.utils.roll_maturities import generate_roll_maturities, RollMaturitySelection

# starts
from vol_trading_strats.backtest.strategies_config import GenericOptionStrategy


logger = logging.getLogger(__name__)


class LogType(str, Enum):
    """
    for time history of portfolio logs
    """
    ADD = 'add'
    CLOSE = 'close'
    HOLD = 'hold'
    ADD_ACCOUNT = 'add_account'
    CLOSE_ACCOUNT = 'close_account'
    HOLD_ACCOUNT = 'hold_account'


def add_to_portfolio_history_log(portfolio_history_log: List[pd.DataFrame],
                                 value_time: pd.Timestamp,
                                 log_type: LogType,
                                 df: pd.DataFrame,
                                 ) -> None:
    """
    each log type is appended to portfolio_history_log
    timestamp is the value_time entry
    """
    df = df.copy()
    if 'timestamp' in df.columns:
        df['timestamp'] = value_time
    else:
        df.insert(loc=0, column='timestamp', value=value_time)
    if log_type in [LogType.ADD_ACCOUNT, LogType.CLOSE_ACCOUNT, LogType.HOLD_ACCOUNT]:
        df.insert(loc=1, column='log_type_account', value=log_type.value)
    else:
        df.insert(loc=1, column='log_type_model', value=log_type.value)
    df = df.reset_index(drop=True)
    portfolio_history_log.append(df)


@timer
def generate_model_portfolio(options_data_dfs: OptionsDataDFs,
                             time_period: TimePeriod,  # simulation time period
                             option_strategy: GenericOptionStrategy,
                             is_apply_open_interest_filter: bool = True,
                             portfolio_event_freq: str = 'D',
                             hour_offset: int = 8,  # to implement new trades
                             is_apply_checks: bool = False,
                             legacy_selection: bool = False
                             ) -> pd.DataFrame:
    """
    Generate model portfolios. legacy_selection preserves the original joint ATM
    and duplicate-leg conventions for archived books.
    model portfolio is evaluated at portfolio_dates
    portfolio dates specify how frequently we need to generate the log: hour or daily
    all roll events must be included in portfolio_dates
    """
    option_strategy.validate_exits()
    portfolio_dates = qis.generate_dates_schedule(time_period=time_period, freq=portfolio_event_freq, hour_offset=hour_offset)

    # 1 generate roll maturities - gen to an account portfolio with is size dependent
    roll_maturities = generate_roll_maturities(options_data_dfs=options_data_dfs,
                                               maturity_selection=option_strategy.maturity_selection,
                                               time_period=time_period,
                                               is_apply_open_interest_filter=is_apply_open_interest_filter,
                                               hour_offset=hour_offset)

    # store portfolio positions
    portfolio_history_log = []

    roll_id = 0
    current_portfolio_frame = None
    for idx, value_time in enumerate(portfolio_dates):

        # 1.a check closed trades due to maturity
        current_portfolio_frame, closed_trades_frame = get_closed_trades_frame(current_portfolio_frame=current_portfolio_frame,
                                                                               value_time=value_time)


        if closed_trades_frame is not None:
            add_to_portfolio_history_log(value_time=value_time,
                                         log_type=LogType.CLOSE,
                                         df=closed_trades_frame,
                                         portfolio_history_log=portfolio_history_log)

        # 2. add new roll trades
        if value_time in roll_maturities.keys():
            roll_id += 1
            open_trades_frame = generate_roll_model_portfolio_frame(slice_ids=roll_maturities[value_time],
                                                                    value_time=value_time,
                                                                    options_data_dfs=options_data_dfs,
                                                                    option_strategy=option_strategy,
                                                                    roll_id=roll_id,
                                                                    legacy_selection=legacy_selection)
            if open_trades_frame is not None and len(open_trades_frame.index) > 0:
                current_portfolio_frame, open_trades_frame = implement_sizing(open_trades_frame=open_trades_frame,
                                                                              current_portfolio_frame=current_portfolio_frame,
                                                                              option_strategy=option_strategy,
                                                                              value_time=value_time,
                                                                              is_apply_checks=is_apply_checks)

                add_to_portfolio_history_log(value_time=value_time,
                                             log_type=LogType.ADD,
                                             df=open_trades_frame,
                                             portfolio_history_log=portfolio_history_log)

        # 3. evaluate current portfolio
        if current_portfolio_frame is not None:  # when holding a portfolio
            add_to_portfolio_history_log(value_time=value_time,
                                         log_type=LogType.HOLD,
                                         df=current_portfolio_frame.copy(),
                                         portfolio_history_log=portfolio_history_log)

    portfolio_history_log = pd.concat(portfolio_history_log).reset_index(drop=True)
    return portfolio_history_log


def generate_roll_model_portfolio_frame(slice_ids: List[str],
                                        value_time: pd.Timestamp,
                                        options_data_dfs: OptionsDataDFs,
                                        option_strategy: GenericOptionStrategy,
                                        roll_id: int = 0,
                                        legacy_selection: bool = False
                                        ) -> pd.DataFrame:
    """
    new version of portfolio roll creation
    for given value_time create option chain and generate model portfolio
    given roll maturities, generate elegible strikes
    return pd.DataFrame
    """
    option_strategy.validate_exits()
    chain = create_chain_at_time(options_data=options_data_dfs, value_time=value_time)

    # get new trades
    open_trades = {}
    for slice_id in slice_ids:
        # for given date roll over eligible time slices
        for idx, (option_type, size, leg_name) in enumerate(
                zip(option_strategy.option_types, option_strategy.sizes, option_strategy.leg_names)):
            # for each time slice create option portfolios
            if legacy_selection and option_strategy.strike_selection == StrikeSelection.ATM:
                # OCA 1bf409d picked the strike on the clean joint wing, then
                # looked up both contracts on the original grid. A missing IV
                # on the opposite wing did not move that leg to a new strike.
                expiry = chain.expiry_slices[slice_id]
                strike = expiry.get_atm_option_strike(option_strategy.nearest_strike_on_grid)
                wing = expiry.puts if option_type == "P" else expiry.calls
                if strike is None:
                    continue
                if strike not in wing.index:
                    raise ValueError(f"Missing {option_type} at joint ATM {strike} on {value_time}")
                contract = wing.loc[strike, SliceColumn.CONTRACT]
            else:
                contract = find_contract_from_strike_or_delta(
                    chain=chain, slice_id=slice_id, option_type=option_type,
                    strike_selection=option_strategy.strike_selection,
                    nearest_strike_on_grid=option_strategy.nearest_strike_on_grid,
                    given_delta=option_strategy.deltas[idx],
                )
            if contract is not None:
                if len(open_trades.keys()) > 0 and contract in open_trades.keys():  # this can occur for thinly spaced strimes and delats
                    logger.debug(f"double selection of contract {contract} for date {value_time} with current portfolio = {open_trades.keys()}")
                    new_contract, nearest_strike_on_grid = contract, option_strategy.nearest_strike_on_grid
                    # Earlier SS repeatedly passed the original side, so a
                    # collision kept only the later leg. Preserve that path on request.
                    for nearest_strike_on_grid in (() if legacy_selection else NearestStrikeOnGrid):
                        new_contract = find_contract_from_strike_or_delta(chain=chain,
                                                                          slice_id=slice_id,
                                                                          option_type=option_type,
                                                                          strike_selection=option_strategy.strike_selection,
                                                                          nearest_strike_on_grid=nearest_strike_on_grid,
                                                                          given_delta=option_strategy.deltas[idx])
                        if new_contract != contract:
                            break
                    if new_contract in open_trades.keys():
                        logger.debug(f"cannot resolve double contract {contract} for date {value_time} - contract is deleted")
                        open_trades.pop(contract)
                    else:
                        contract = new_contract
                        logger.debug(
                            f"changed nearest_strike_on_grid from {option_strategy.nearest_strike_on_grid} to {nearest_strike_on_grid}")
                        logger.debug(f"substituted contract is {contract}")

                contract_data = chain.get_contract_data(contract=contract)
                open_trades[contract] = dict(roll_id=roll_id,
                                             size=size,
                                             allocated_size=None,
                                             leg_name=leg_name,
                                             date=value_time,
                                             contract_data=contract_data.to_dict())
    open_trades_frame = pd.DataFrame.from_dict(open_trades, orient='index')
    open_trades_frame = open_trades_frame.reset_index(names='contract')
    open_trades_frame.insert(loc=0, column='trade_id', value=[f"{roll_id}_{n}" for n in range(len(open_trades_frame.index))])
    return open_trades_frame


def get_closed_trades_frame(current_portfolio_frame: Optional[pd.DataFrame],
                            value_time: pd.Timestamp
                            ) -> Tuple[Optional[pd.DataFrame], Optional[pd.DataFrame]]:
    """
    check maturities in portfolio of optiontrade and generate trade close events
    """
    if current_portfolio_frame is None:
        return None, None
    open_trades_idx = []
    closed_trades_idx = []
    for idx, contract_data in enumerate(current_portfolio_frame['contract_data']):
        mat_date = contract_data['expiry']
        ttm = compute_time_to_maturity(maturity_time=mat_date, value_time=value_time)
        if ttm <= 0.0001:  # less than one hour left = 1.0 / 365.0 /24.0
            closed_trades_idx.append(idx)
        else:
            open_trades_idx.append(idx)
    if len(closed_trades_idx) > 0:
        current_portfolio_frame_ = current_portfolio_frame.iloc[open_trades_idx, :].copy()
        closed_trades_frame = current_portfolio_frame.iloc[closed_trades_idx, :].copy()
    else:
        current_portfolio_frame_ = current_portfolio_frame.copy()
        closed_trades_frame = None

    return current_portfolio_frame_, closed_trades_frame


def get_allocation_step_by_weekday(value_time: pd.Timestamp):
    """
    assumption is that a new roll implemented starting on Friday to the next Thursday in equal steps
    we are matching constant step allocation of 0.2 per day:
    Additive	constant step	cum allocated	remaining balance
    Friday	0.2	0.2	0.8
    Monday	0.2	0.4	0.6
    Tuesday	0.2	0.6	0.4
    Wednesday	0.2	0.8	0.2
    Thursday	0.2	1	0

    Multiplicative	multistep	cum allocated	remaining balance
    Friday	0.2	0.2	0.8
    Monday	0.4	0.4	0.6
    Tuesday	0.6	0.6	0.4
    Wednesday	0.8	0.8	0.2
    Thursday	1	1	0
    """
    weekday = value_time.weekday()
    allocation_step_per_day = {4: 0.2,  # Friday
                               0: 0.4,  # Monday
                               1: 0.6,  # Tuesday
                               2: 0.8,  # Wednesday
                               3: 0.8  # Thursday  use 0.8 instead of 1.0
                               }
    return allocation_step_per_day[weekday]


def aggregate_trades_frame(trades_frame: pd.DataFrame,
                           option_strategy: GenericOptionStrategy,
                           allocation_step: float = 1.0
                           ) -> pd.DataFrame:
    """
    aggregate open trades
    """
    data = {}
    unique_options = dict(tuple(trades_frame.groupby('contract')))  # generate {contract: pd.Dataframe}
    for contract, options in unique_options.items():
        size, allocated_size = 0, 0
        leg_name = None
        for option in options.itertuples():
            size += option.size
            allocated_size += option.allocated_size or 0.0
            leg_name = option.leg_name
        data[contract] = dict(size=size, allocated_size=allocated_size, leg_name=leg_name)
    df = pd.DataFrame.from_dict(data, orient='index')
    # total size of leg allocation is defined by the strategy leg size
    df['leg_allocation'] = df['leg_name'].map({k: v for k, v in zip(option_strategy.leg_names, option_strategy.sizes)})
    # sum of size by option peg
    df['total_size_by_leg'] = df['size'].groupby(df['leg_name']).transform('sum')
    # contract allocation is its size weighted by the leg weights
    df['contract_allocation'] = df['size'].multiply(df['leg_allocation']).divide(df['total_size_by_leg'])
    # given allocated size by leg
    df['allocated_size_by_leg'] = df['allocated_size'].groupby(df['leg_name']).transform('sum')
    # weighted trade allocation for available allocation: this will be used to assign weights for new allocation
    df['trade_weight_in_leg'] = df['contract_allocation'].divide(df['leg_allocation'])
    # how much allocation is available per leg
    df['available_allocation_by_leg'] = df['leg_allocation'].subtract(df['allocated_size_by_leg'])
    # how much we can change the new allocation
    df['change'] = allocation_step * df['contract_allocation'].subtract(df['allocated_size'])
    # new allocation is the change + existing
    df['allocation'] = df['change'].add(df['allocated_size'])
    df = df.reset_index(names='contract')
    return df


def implement_sizing(open_trades_frame: pd.DataFrame,
                     current_portfolio_frame: Optional[pd.DataFrame],
                     option_strategy: GenericOptionStrategy,
                     value_time: pd.Timestamp,
                     allocation_step: Optional[float] = None,
                     is_apply_checks: bool = True
                     ) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    open_trades_frame is the frame with new open trades
    current_portfolio_frame is the frame with current portfolio
    both are produced by generate_roll_model_portfolio_frame()
    """
    if allocation_step is None:
        if option_strategy.maturity_selection in [RollMaturitySelection.BUSINESS_DAYS_2W_FRIDAY,
                                                  RollMaturitySelection.BUSINESS_DAYS_1M_FRIDAY]:
            allocation_step = get_allocation_step_by_weekday(value_time=value_time)
        else:
            allocation_step = 1.0

    aggregated_open_contracts = aggregate_trades_frame(trades_frame=open_trades_frame,
                                                       option_strategy=option_strategy,
                                                       allocation_step=allocation_step)

    if current_portfolio_frame is None or len(current_portfolio_frame.index) == 0:  # all allocation to new trades
        current_portfolio_frame = open_trades_frame.copy()
        # most important is that open trades are unique so the size of frame is same
        allocated_size = {k: v for k, v in zip(aggregated_open_contracts['contract'].to_list(), aggregated_open_contracts['allocation'].to_numpy())}
        current_portfolio_frame['allocated_size'] = current_portfolio_frame['contract'].map(allocated_size)
        open_trades_frame['allocated_size'] = open_trades_frame['contract'].map(allocated_size)

    else:   # assign residual allocation
        aggregated_current_contracts = aggregate_trades_frame(trades_frame=current_portfolio_frame,
                                                              option_strategy=option_strategy,
                                                              allocation_step=allocation_step)

        # change the allocation using available_allocation_by_leg and trade_weight_in_leg
        current_available_allocation_by_leg = {k: v for k, v in zip(aggregated_current_contracts['leg_name'], aggregated_current_contracts['available_allocation_by_leg'])}
        aggregated_open_contracts['available_allocation_by_leg'] = aggregated_open_contracts['leg_name'].map(current_available_allocation_by_leg)
        aggregated_open_contracts['change'] = allocation_step * aggregated_open_contracts['available_allocation_by_leg'].multiply(aggregated_open_contracts['trade_weight_in_leg'])
        aggregated_open_contracts['allocation'] = aggregated_open_contracts['change'] #.add(df['allocated_size'])

        allocated_size = {k: v for k, v in zip(aggregated_open_contracts['contract'].to_list(), aggregated_open_contracts['allocation'].to_numpy())}
        open_trades_frame['allocated_size'] = open_trades_frame['contract'].map(allocated_size)
        current_portfolio_frame = pd.concat([current_portfolio_frame, open_trades_frame], axis=0)

        # implement checks
        if is_apply_checks:
            opened_allocation_by_leg = {k: v for k, v in zip(aggregated_open_contracts['leg_name'], aggregated_open_contracts['allocation'])}
            balances, net = {}, {}
            current_df_by_leg = current_portfolio_frame['allocated_size'].groupby(current_portfolio_frame['leg_name']).sum()
            for k, v in zip(option_strategy.leg_names, option_strategy.sizes):
                balances[k] = f"given={v}, current={current_df_by_leg[k]}, new={opened_allocation_by_leg[k]}, " \
                              f"total={current_df_by_leg[k]+opened_allocation_by_leg[k]}," \
                              f"net={current_df_by_leg[k]+opened_allocation_by_leg[k]-v}"
                net[k] = v - (current_df_by_leg[k]+opened_allocation_by_leg[k])
            net = pd.Series(net)
            if np.any(net<option_strategy.sizes):
                raise ValueError(f"net balances are not matched:\n{balances}\n{net}")
            logger.debug(balances)
            logger.debug(net)

    return current_portfolio_frame, open_trades_frame
