"""
core modul for backtesting account portfolios
"""
from __future__ import annotations

from typing import Optional, Tuple

import matplotlib.pyplot as plt
import numpy as np

# package
import pandas as pd
import qis
import vanilla_option_pricers.bachelier as nor

# chain analytics
from option_chain_analytics import (
    OptionsDataDFs,
    SliceColumn,
    get_contract_execution_price,
)
from qis import TimePeriod
from vol_trading_strats.backtest.diagnostics import timer

# strats
from vol_trading_strats.backtest.account_report_data import (
    AccountSpecs,
    DeltaHedging,
    DeltaType,
    PnlAccounting,
    PortfolioSizing,
    ReportData,
)
from vol_trading_strats.backtest.generate_model_portfolio import (
    LogType,
    add_to_portfolio_history_log,
    generate_model_portfolio,
)
from vol_trading_strats.backtest.account_risk import AccountRiskPolicy, EquityStop
from vol_trading_strats.backtest.funding import funding_pnl, hourly_rates
from vol_trading_strats.backtest.model_portfolio import (
    ModelPortfolioError,
    ReplayQuotes,
    execution_log,
    validate_instructions,
    validate_model_portfolio,
)
from vol_trading_strats.backtest.settlement import (
    OptionSettlementPolicy,
    evaluate_cash_intrinsic_settlement,
    get_position_multipliers,
)
from vol_trading_strats.backtest.strategies_config import GenericOptionStrategy


@timer
def backtest_account_portfolio(options_data_dfs: OptionsDataDFs,
                               model_portfolio_history_log: pd.DataFrame,
                               account_specs: AccountSpecs,
                               option_strategy: Optional[GenericOptionStrategy],
                               time_period: TimePeriod,
                               account_portfolio_event_freq: Optional[str] = 'D',
                               hour_offset: Optional[int] = 8,
                               record_account_portfolio_history_log: bool = False,
                               settlement_policy: OptionSettlementPolicy = OptionSettlementPolicy.CRYPTO_EXPIRY_MARK,
                               max_stale_option_sessions: int = 0,
                               use_forward_delta: bool = False,
                               exact_hourly_end: bool = False,
                               realized_funding: Optional[pd.Series] = None,
                               entry_log: Optional[list] = None,
                               *,
                               historical: bool = True,
                               strategy_id: Optional[str] = None,
                               description: Optional[str] = None,
                               reconcile: bool = False,
                               risk_policy: Optional[AccountRiskPolicy] = None,
                               ) -> ReportData:
    """
    Track open positions, closes and rebalancing cash flows.

    Pass realized_funding for decimal ending-hour accruals on the prior
    crypto hedge, including hours without option marks. None preserves
    grouped OCA funding. Supply an empty entry_log to collect actual fills.

    Set exact_hourly_end to stop at the supplied timestamp, including midnight.
    By default qis expands a midnight end to the whole last day.

    Set use_forward_delta to recover the pre-April 2024 inverse hedge:
    convert each leg to USD with its dated forward, then size the hedge
    in perpetual units. The later default uses the perpetual for both.

    ``max_stale_option_sessions`` permits a held contract's latest earlier
    mark to be carried for a bounded number of evaluation sessions when the
    rest of the chain is present but that contract is missing. The default
    remains strict. Quote-based closes always require a current option quote.

    Validate the dated model before sizing. ReportData.model_event_log reconciles
    each action to a signed account quantity even when detailed history is off.
    """
    # The compatibility entry point retains the historical timing by default.
    # All decisions are carried by the log. Strategy metadata is optional.
    if not isinstance(account_specs, AccountSpecs):
        raise TypeError("account_specs must be AccountSpecs")
    account_specs.validate(historical=historical)
    if risk_policy is not None:
        if not isinstance(risk_policy, AccountRiskPolicy):
            raise TypeError("risk_policy must be an AccountRiskPolicy")
        if historical:
            raise ValueError("Account risk controls require current replay, not historical mode")
        reconcile = True
    if option_strategy is not None:
        GenericOptionStrategy.validate_exits(option_strategy)
    if strategy_id is None:
        strategy_id = getattr(option_strategy, "name", "Portfolio")
    if description is None:
        description = getattr(option_strategy, "description", "")
    if type(max_stale_option_sessions) is not int or max_stale_option_sessions < 0:
        raise ValueError('max_stale_option_sessions must be a non-negative integer')
    # performance_evaluation_index can be finer than frequency for model_portfolio_history_log
    performance_evaluation_index = qis.generate_dates_schedule(time_period=time_period,
                                                               freq=account_portfolio_event_freq,
                                                               hour_offset=hour_offset)
    if exact_hourly_end and account_portfolio_event_freq == "h":
        performance_evaluation_index = performance_evaluation_index[
            performance_evaluation_index <= time_period.end
        ]
    if risk_policy is None:
        model_portfolio_history_log = validate_model_portfolio(
            model_portfolio_history_log,
            data=options_data_dfs,
            account_clock=performance_evaluation_index,
            settlement_policy=settlement_policy,
        )
    else:
        model_portfolio_history_log, clock = validate_instructions(
            model_portfolio_history_log, performance_evaluation_index, settlement_policy
        )
        order_quotes = ReplayQuotes(options_data_dfs, clock, settlement_policy, model_portfolio_history_log)
    fills = {}
    pending_entries = []
    # Market and settlement conventions are explicit: do not infer them from
    # ticker names or partially populated provider columns.
    if settlement_policy.uses_cash_accounting:
        policy_name = settlement_policy.name
        if use_forward_delta:
            raise ValueError("Forward delta conversion requires a crypto perpetual hedge")
        if account_specs.pnl_accounting is not PnlAccounting.USD:
            raise ValueError(f'{policy_name} requires PnlAccounting.USD')
        if account_specs.portfolio_sizing not in (
            PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
            PortfolioSizing.USD_NAV_LEVEL,
        ):
            raise ValueError(f'{policy_name} requires USD-based portfolio sizing')
        if account_specs.delta_type is not DeltaType.MARKED:
            raise ValueError(f'{policy_name} currently requires DeltaType.MARKED')
        if account_specs.delta_risk_var_limit is not None:
            raise ValueError(
                f'{policy_name} does not support delta_risk_var_limit because the legacy '
                'volatility estimator is calibrated to hourly crypto data'
            )
        if (
            settlement_policy is OptionSettlementPolicy.US_INDEX_OPTION_MARK
            and account_specs.delta_hedging is not DeltaHedging.NONE
        ):
            raise ValueError(
                'US_INDEX_OPTION_MARK requires DeltaHedging.NONE unless an explicit '
                'tradable index-futures hedge is added'
            )
        spot_price = options_data_dfs.get_spot_price(index=performance_evaluation_index)
        perp_price = spot_price.copy()
        funding_rate = pd.Series(0.0, index=performance_evaluation_index, name=options_data_dfs.ticker)
    else:
        spot_price, perp_price = options_data_dfs.get_spot_and_perp_price(index=performance_evaluation_index)
        if account_specs.delta_hedging is DeltaHedging.NONE:
            funding_rate = pd.Series(0.0, index=performance_evaluation_index)
        elif realized_funding is None:
            funding_rate = options_data_dfs.get_funding_rate(
                freq=account_portfolio_event_freq, index=performance_evaluation_index
            )

    if realized_funding is not None:
        if settlement_policy.uses_cash_accounting or account_specs.delta_hedging != DeltaHedging.DYNAMIC:
            raise ValueError("Hourly funding requires a dynamically hedged crypto account")
        hourly_rates(realized_funding, performance_evaluation_index)
        funding_rate = realized_funding

    # OCA 6.1.1's lazy get_ewm_vol uses the old qis af keyword.
    # Estimate on the original feed clock before aligning to the account.
    if account_specs.delta_risk_var_limit is not None:
        hourly_returns = np.log(options_data_dfs.spot_data['close']).diff().fillna(0.0)
        hedge_vol = qis.compute_ewm_vol(
            data=hourly_returns, span=168, annualize=True, annualization_factor=365 * 24,
        ).reindex(performance_evaluation_index, method="ffill")

    if not np.isfinite(spot_price).all() or (spot_price <= 0).any():
        raise ValueError("Account clock requires finite positive spot prices")
    if not np.isfinite(perp_price).all() or (perp_price <= 0).any():
        raise ValueError("Account clock requires finite positive hedge prices")
    # 1 create groups
    # split model portfolios by type
    model_portfolios_by_type = model_portfolio_history_log.groupby('log_type_model')
    empty_trades = pd.DataFrame(columns=['timestamp'])
    added_trades = (model_portfolios_by_type.get_group(LogType.ADD.value)
                    if LogType.ADD.value in model_portfolios_by_type.groups else empty_trades)
    closed_trades = (model_portfolios_by_type.get_group(LogType.CLOSE.value)
                     if LogType.CLOSE.value in model_portfolios_by_type.groups else empty_trades)
    # each group is split by timestamp
    added_trades_by_timestamps = added_trades.groupby('timestamp', sort=True)
    closed_trades_by_timestamps = closed_trades.groupby('timestamp', sort=True)

    # coin tracker setter
    cum_option_realised_coin_pnl = pd.Series(0.0, index=performance_evaluation_index, name='cum_option_realised_pnl')
    option_mtm_coin_pnl = pd.Series(0.0, index=performance_evaluation_index, name='option_mtm_pnl')
    cum_option_total_coin_pnl = pd.Series(0.0, index=performance_evaluation_index, name='cum_option_total_pnl')
    cum_delta_coin_pnl = pd.Series(0.0, index=performance_evaluation_index, name='cum_delta_pnl')
    cum_portfolio_total_coin_pnl = pd.Series(0.0, index=performance_evaluation_index, name='cum_portfolio_total_pnl')
    portfolio_coin_nav = pd.Series(0.0, index=performance_evaluation_index, name='portfolio_nav')
    option_value = pd.Series(0.0, index=performance_evaluation_index, name="option_value")

    # usd tracker setter
    cum_option_realised_usd_pnl = pd.Series(0.0, index=performance_evaluation_index, name='cum_option_realised_pnl')
    option_mtm_usd_pnl = pd.Series(0.0, index=performance_evaluation_index, name='option_mtm_pnl')
    cum_option_total_usd_pnl = pd.Series(0.0, index=performance_evaluation_index, name='cum_option_total_pnl')
    cum_delta_usd_pnl = pd.Series(0.0, index=performance_evaluation_index, name='cum_delta_pnl')
    cum_portfolio_total_usd_pnl = pd.Series(0.0, index=performance_evaluation_index, name='cum_portfolio_total_pnl')
    portfolio_usd_nav = pd.Series(0.0, index=performance_evaluation_index, name='portfolio_nav')

    # delta and static long positions
    portfolio_delta_hedge_coin = pd.Series(0.0, index=performance_evaluation_index, name='portfolio_delta_hedge')
    delta_tr_costs_coin = pd.Series(0.0, index=performance_evaluation_index, name='delta_tr_costs')
    delta_tr_costs_usd = pd.Series(0.0, index=performance_evaluation_index, name='delta_tr_costs')
    delta_funding_costs_coin = pd.Series(0.0, index=performance_evaluation_index, name='delta_funding_costs')
    delta_funding_costs_usd = pd.Series(0.0, index=performance_evaluation_index, name='delta_funding_costs')

    # use nan to indicate backfill for missing valuation data
    delta = pd.Series(np.nan, index=performance_evaluation_index, name='delta')
    theta = pd.Series(np.nan, index=performance_evaluation_index, name='theta')
    gamma = pd.Series(np.nan, index=performance_evaluation_index, name='gamma')
    vega = pd.Series(np.nan, index=performance_evaluation_index, name='vega')

    # implement rules for updating the pnl here
    def update_pnl_tracking(idx_: int,
                            option_realized_coin_pnl_t_: float,
                            option_mtm_coin_pnl_t_: float,
                            delta_mtm_coin_pnl_t_: float,
                            option_mtm_usd_pnl_t_: float,
                            delta_mtm_usd_usd_t_: float,
                            option_realized_usd_pnl_t_: float,
                            spot_price_t_: float,  # for p&L tracking
                            ) -> None:
        # new coin p&l recording
        cum_option_realised_coin_pnl.iloc[idx_] = cum_option_realised_coin_pnl.iloc[idx_ - 1] + option_realized_coin_pnl_t_
        option_mtm_coin_pnl.iloc[idx_] = option_mtm_coin_pnl_t_
        cum_option_total_coin_pnl.iloc[idx_] = cum_option_realised_coin_pnl.iloc[idx_] + option_mtm_coin_pnl_t_
        cum_delta_coin_pnl.iloc[idx_] = cum_delta_coin_pnl.iloc[idx_ - 1] + delta_mtm_coin_pnl_t_
        cum_portfolio_total_coin_pnl.iloc[idx_] = cum_option_total_coin_pnl.iloc[idx_] + cum_delta_coin_pnl.iloc[idx_]
        portfolio_coin_nav.iloc[idx_] = coin_deposit0 + cum_portfolio_total_coin_pnl.iloc[idx_] + invested_coin_position.iloc[idx_]

        # new usd p&l recording
        cum_option_realised_usd_pnl.iloc[idx_] = cum_option_realised_usd_pnl.iloc[idx_ - 1] + option_realized_usd_pnl_t_
        option_mtm_usd_pnl.iloc[idx_] = option_mtm_usd_pnl_t_
        cum_option_total_usd_pnl.iloc[idx_] = cum_option_realised_usd_pnl.iloc[idx_] + option_mtm_usd_pnl_t_
        cum_delta_usd_pnl.iloc[idx_] = cum_delta_usd_pnl.iloc[idx_ - 1] + delta_mtm_usd_usd_t_
        cum_portfolio_total_usd_pnl.iloc[idx_] = cum_option_total_usd_pnl.iloc[idx_] + cum_delta_usd_pnl.iloc[idx_]
        portfolio_usd_nav.iloc[idx_] = usd_deposit0 + cum_portfolio_total_usd_pnl.iloc[idx_] + invested_coin_position.iloc[idx_] * spot_price_t_

    # for covered strategies and delta-hedging we add stracking of stop pnl
    is_delta_mtm_tracked = False
    if account_specs.delta_hedging != DeltaHedging.NONE:
        is_delta_mtm_tracked = True

    # set initial conditions
    coin_deposit0, usd_deposit0 = account_specs.get_coin_usd_deposit0(reference_price=spot_price.iloc[0])
    portfolio_coin_nav.iloc[0] = coin_deposit0
    portfolio_usd_nav.iloc[0] = usd_deposit0

    coin_account = account_specs.pnl_accounting is PnlAccounting.COIN
    native_nav = portfolio_coin_nav if coin_account else portfolio_usd_nav
    stop = (EquityStop(risk_policy, native_nav.iloc[0], performance_evaluation_index)
            if risk_policy is not None else None)

    # Covered strategies hold the initial coin deposit directly.
    if account_specs.portfolio_sizing == PortfolioSizing.REINVESTED_COIN_LEVEL:
        invested_coin_position = pd.Series(coin_deposit0, index=performance_evaluation_index, name='invested_coin_position')
        coin_deposit0 = 0.0
        usd_deposit0 = 0.0
    else:
        invested_coin_position = pd.Series(0.0, index=performance_evaluation_index, name='invested_coin_position')

    # to keep track of the account portfolio
    account_portfolio_history_log = []

    def position_risk(positions, quotes, timestamp, perp):
        if positions.empty:
            return (0.0,) * 5
        return evaluate_portfolio_risk(
            valuation_data=quotes, portfolio=positions, value_time=timestamp,
            delta_type=account_specs.delta_type,
            perp_price=None if use_forward_delta else perp,
            settlement_policy=settlement_policy,
            allow_missing_greeks=account_specs.delta_hedging is DeltaHedging.NONE,
        )

    def hedge_trade(i, greeks, force_flat=False):
        """Use the same net hedge and cost calculation for admission and execution."""
        prior = portfolio_delta_hedge_coin.iloc[i - 1]
        perp = perp_price.iloc[i]
        target = 0.0 if force_flat else -greeks[1] / perp
        if not force_flat and prior == 0 and greeks[0] == 0:
            target = prior
        elif not force_flat and account_specs.delta_risk_var_limit is not None:
            spot = spot_price.iloc[i]
            level = account_specs.get_trade_level_usd(
                spot_price_t=spot, current_nav_coin=portfolio_coin_nav.iloc[i],
                current_nav_usd=portfolio_usd_nav.iloc[i],
            )
            if hedge_vol.iloc[i] * abs((target - prior) * spot) < abs(level * account_specs.delta_risk_var_limit):
                target = prior
        traded = abs(target - prior)
        rate = account_specs.delta_trc_volume
        return target, rate * traded, rate * (traded * perp)

    # start loop by performance evaluation timestamps
    last_portfolio = pd.DataFrame()
    last_held_valuation: dict[str, pd.Series] = {}
    last_held_seen_index: dict[str, int] = {}
    option_session_index = -1
    for idx, value_time in enumerate(performance_evaluation_index):

        if idx == 0:  # skip the initial
            continue

        # set up t-period pnls
        spot_price_t = spot_price.iloc[idx]
        perp_price_t = perp_price.iloc[idx]
        option_realized_coin_pnl_t, option_realized_usd_pnl_t = 0.0, 0.0
        option_mtm_coin_pnl_t, option_mtm_usd_pnl_t = 0.0, 0.0
        delta_mtm_coin_pnl_t, delta_mtm_usd_usd_t = 0.0, 0.0

        portfolio_delta_hedge_coin_t = portfolio_delta_hedge_coin.iloc[idx - 1]

        invested_coin_position.iloc[idx] = invested_coin_position.iloc[idx-1]

        # compute realized spot pnl
        if is_delta_mtm_tracked:
            if account_specs.delta_hedging == DeltaHedging.DYNAMIC:
                portfolio_delta_hedge_coin0 = portfolio_delta_hedge_coin.iloc[idx - 1]
                if settlement_policy.uses_cash_accounting:
                    delta_mtm_usd_usd_t = portfolio_delta_hedge_coin0 * (
                        spot_price_t - spot_price.iloc[idx - 1]
                    )
                    delta_mtm_coin_pnl_t = delta_mtm_usd_usd_t / spot_price_t
                else:
                    perp_btc_change = (perp_price_t - perp_price.iloc[idx - 1]) / perp_price_t
                    delta_mtm_coin_pnl_t = portfolio_delta_hedge_coin0 * perp_btc_change
                    delta_mtm_usd_usd_t = portfolio_delta_hedge_coin0 * perp_btc_change * spot_price_t

        # get options data
        valuation_data = options_data_dfs.get_time_slice(timestamp=value_time)
        if not valuation_data.empty:
            option_session_index += 1
        if max_stale_option_sessions and not valuation_data.empty and len(last_portfolio.index) > 0:
            held_contracts = last_portfolio['contract'].astype(str).drop_duplicates()
            present_contracts = held_contracts[held_contracts.isin(valuation_data.index)]
            for contract in present_contracts:
                last_held_valuation[contract] = valuation_data.loc[contract].copy()
                last_held_seen_index[contract] = option_session_index
            if max_stale_option_sessions > 0:
                missing_contracts = held_contracts[~held_contracts.isin(valuation_data.index)]
                fallback_contracts = [
                    contract
                    for contract in missing_contracts
                    if contract in last_held_valuation
                    and option_session_index - last_held_seen_index[contract]
                    <= max_stale_option_sessions
                ]
                if fallback_contracts:
                    fallback = pd.DataFrame(
                        [last_held_valuation[contract] for contract in fallback_contracts],
                        index=fallback_contracts,
                    )
                    fallback.index.name = valuation_data.index.name
                    valuation_data = pd.concat([valuation_data, fallback], axis=0)

        # A refused opening cannot have a matching close. A stopped account
        # stays flat even if the input model continues to issue instructions.
        closing = None
        if value_time in closed_trades_by_timestamps.groups and not last_portfolio.empty:
            closing = closed_trades_by_timestamps.get_group(value_time).copy()
            if stop is not None:
                closing = closing.loc[~closing.trade_id.isin(stop.declined)].copy()
                order_quotes.check(closing)
        has_closes = closing is not None and not closing.empty
        has_cash_settlement = settlement_policy.uses_cash_intrinsic_settlement and has_closes
        if ((valuation_data.empty or len(valuation_data.index) == 0)
                and not has_cash_settlement):  # for empty valuation data we just report the last portfolo
            if realized_funding is not None:
                accrual = funding_pnl(funding_rate.iloc[idx], portfolio_delta_hedge_coin_t)
                delta_funding_costs_coin.iloc[idx] = accrual
                delta_funding_costs_usd.iloc[idx] = accrual * spot_price_t
                delta_mtm_coin_pnl_t += accrual
                delta_mtm_usd_usd_t += accrual * spot_price_t
            if stop is not None:
                prior = native_nav.iloc[idx - 1]
                income = delta_mtm_coin_pnl_t if coin_account else delta_mtm_usd_usd_t
                stop.observe(value_time, prior, prior + income)
                if not stop.stopped and value_time in added_trades_by_timestamps.groups:
                    # Fail explicitly if an eligible order has no session.
                    order_quotes.check(added_trades_by_timestamps.get_group(value_time).copy())
                if stop.stopped and not last_portfolio.empty:
                    # No current market. A carried price cannot be an exit fill.
                    raise ModelPortfolioError(
                        f"Equity stop at {value_time}: missing current exit quote",
                        last_portfolio.assign(timestamp=value_time, log_type_model="close"),
                    )
                if stop.stopped and portfolio_delta_hedge_coin_t:
                    portfolio_delta_hedge_coin_t, fee_coin, fee_usd = hedge_trade(idx, (), force_flat=True)
                    delta_tr_costs_coin.iloc[idx] = fee_coin
                    delta_tr_costs_usd.iloc[idx] = fee_usd
                    delta_mtm_coin_pnl_t -= fee_coin
                    delta_mtm_usd_usd_t -= fee_usd
            # No option session. Carry option marks but book the interval hedge flows.
            option_value.iloc[idx] = option_value.iloc[idx - 1]
            update_pnl_tracking(idx_=idx,
                                option_realized_coin_pnl_t_=option_realized_coin_pnl_t,
                                option_mtm_coin_pnl_t_=option_mtm_coin_pnl.iloc[idx-1],
                                delta_mtm_coin_pnl_t_=delta_mtm_coin_pnl_t,
                                option_mtm_usd_pnl_t_=option_mtm_usd_pnl.iloc[idx-1],
                                delta_mtm_usd_usd_t_=delta_mtm_usd_usd_t,
                                option_realized_usd_pnl_t_=option_realized_usd_pnl_t,
                                spot_price_t_=spot_price_t)
            # delta
            portfolio_delta_hedge_coin.iloc[idx] = portfolio_delta_hedge_coin_t
            continue  # skip next steps

        # 1. Settle due lots before considering any replacement exposure.
        if has_closes:
            closed_trades_inds = last_portfolio['trade_id'].isin(closing['trade_id'])
            closed_portfolio_trades = last_portfolio.loc[closed_trades_inds, :]

            # evaluate realized pnl of close trades
            # coin_value_t, usd_value_t do not matter, we only need them for open trades
            if settlement_policy.uses_cash_intrinsic_settlement:
                coin_value_t_, usd_value_t_, option_realized_coin_pnl_t, option_realized_usd_pnl_t \
                    = evaluate_cash_intrinsic_settlement(
                        portfolio=closed_portfolio_trades,
                        spot_price=spot_price_t,
                    )
            else:
                coin_value_t_, usd_value_t_, option_realized_coin_pnl_t, option_realized_usd_pnl_t \
                    = evaluate_portfolio_pnl(valuation_data=valuation_data,
                                             portfolio=closed_portfolio_trades,
                                             value_time=value_time,
                                             settlement_policy=settlement_policy,
                                             spot_price=spot_price_t)
            for lot in closed_portfolio_trades.itertuples(index=False):
                fills[value_time, "close", lot.trade_id, lot.contract] = lot.num_contracts
            # for portfolio history log -> change the state
            if record_account_portfolio_history_log:
                add_to_portfolio_history_log(portfolio_history_log=account_portfolio_history_log,
                                             value_time=value_time,
                                             log_type=LogType.CLOSE_ACCOUNT,
                                             df=closed_portfolio_trades)
            # update last portfolio
            last_portfolio = last_portfolio.loc[closed_trades_inds == False, :]

            # for covered strategies with portfolio_sizing=PortfolioSizing.REINVESTED_COIN_LEVEL
            # we need to adjust the invested coin position to reflect that options p&L is added to invested coin
            if account_specs.portfolio_sizing == PortfolioSizing.REINVESTED_COIN_LEVEL:
                invested_coin_position.iloc[idx] = invested_coin_position.iloc[idx-1] + option_realized_coin_pnl_t
                option_realized_coin_pnl_t = 0.0
                option_realized_usd_pnl_t = 0.0

        # 2. update evaluation of last portfolio before adding new trades
        if len(last_portfolio.index) > 0:
            if stop is not None:
                stop.check_marks(value_time, last_portfolio, valuation_data)
            coin_value_t, usd_value_t, option_mtm_coin_pnl_t, option_mtm_usd_pnl_t \
                = evaluate_portfolio_pnl(valuation_data=valuation_data,
                                         portfolio=last_portfolio,
                                         value_time=value_time,
                                         settlement_policy=settlement_policy,
                                         spot_price=spot_price_t)
        else:
            coin_value_t = 0.0
            usd_value_t = 0.0

        # 3. update tracked p&l stats
        update_pnl_tracking(idx_=idx,
                            option_realized_coin_pnl_t_=option_realized_coin_pnl_t,
                            option_mtm_coin_pnl_t_=option_mtm_coin_pnl_t,
                            delta_mtm_coin_pnl_t_=delta_mtm_coin_pnl_t,
                            option_mtm_usd_pnl_t_=option_mtm_usd_pnl_t,
                            delta_mtm_usd_usd_t_=delta_mtm_usd_usd_t,
                            option_realized_usd_pnl_t_=option_realized_usd_pnl_t,
                            spot_price_t_=spot_price_t)

        # The ending interval's funding belongs to the hedge carried into this
        # timestamp. Include it for the loss check before any replacement orders.
        if stop is not None:
            due = (funding_pnl(funding_rate.iloc[idx], portfolio_delta_hedge_coin_t)
                   if is_delta_mtm_tracked else 0.0)
            marked = native_nav.iloc[idx] + (due if coin_account else due * spot_price_t)
            stop.observe(value_time, native_nav.iloc[idx - 1], marked)

        # 4. Each opening in the batch uses the same pre-entry NAV.
        implemented_open_trades = None
        if value_time in added_trades_by_timestamps.groups and (stop is None or not stop.stopped):
            current_nav_coin = portfolio_coin_nav.iloc[idx]
            current_nav_usd = portfolio_usd_nav.iloc[idx]
            # Funding for the ending interval belongs to the previous hedge.
            # Include it in current sizing, then post it once in the final P&L.
            if not historical and account_specs.delta_hedging is DeltaHedging.DYNAMIC:
                accrued = funding_pnl(funding_rate.iloc[idx], portfolio_delta_hedge_coin_t)
                current_nav_coin += accrued
                current_nav_usd += accrued * spot_price_t
            # get df of added trades for this time stamp
            added_open_trades = added_trades_by_timestamps.get_group(value_time).copy()
            if stop is not None:
                order_quotes.check(added_open_trades)
            # The low-level price helper can also be used to inspect missing
            # sides. Reject unusable quotes here before placing any orders.
            if not historical and account_specs.is_trade_at_bid_ask:
                quotes = valuation_data.loc[added_open_trades.contract]
                bid = quotes.get(SliceColumn.BID_PRICE)
                ask = quotes.get(SliceColumn.ASK_PRICE)
                if (bid is None or ask is None or not np.isfinite(bid).all() or not np.isfinite(ask).all()
                        or (bid <= 0).any() or (ask < bid).any()):
                    raise ModelPortfolioError("Side fills require valid two-sided quotes", model_portfolio_history_log)
            implemented_open_trades = implement_open_trades_for_account_specs(account_specs=account_specs,
                                                                              added_open_trades=added_open_trades,
                                                                              valuation_data=valuation_data,
                                                                              current_nav_coin=current_nav_coin,
                                                                              current_nav_usd=current_nav_usd,
                                                                              spot_price=spot_price_t,
                                                                              invested_coin_position=invested_coin_position.iloc[idx],
                                                                              settlement_policy=settlement_policy)
            for lot in implemented_open_trades.itertuples(index=False):
                values = (lot.num_contracts, lot.execution_price_coin, lot.execution_price_usd)
                if not np.isfinite(values).all() or not lot.num_contracts:
                    raise ModelPortfolioError(
                        f"Invalid account fill for {lot.trade_id}", model_portfolio_history_log
                    )

        # A cost-only breach rejects the proposed batch atomically. Never
        # charge a fee for a rejected order or hedge a position that was refused.
        greeks = None
        if stop is not None and not stop.stopped:
            if implemented_open_trades is not None:
                _, _, entry_coin, entry_usd = evaluate_portfolio_pnl(
                    valuation_data, implemented_open_trades, value_time, settlement_policy, spot_price_t
                )
                projected = marked + (entry_coin if coin_account else entry_usd)
                if is_delta_mtm_tracked:
                    candidate = pd.concat([last_portfolio, implemented_open_trades])
                    greeks = position_risk(candidate, valuation_data, value_time, perp_price_t)
                    _, fee_coin, fee_usd = hedge_trade(idx, greeks)
                    projected -= fee_coin if coin_account else fee_usd
                if not stop.admit(value_time, implemented_open_trades, projected):
                    order_quotes.decline(implemented_open_trades)
                    implemented_open_trades = None
                    greeks = None
            if implemented_open_trades is None and is_delta_mtm_tracked:
                greeks = position_risk(last_portfolio, valuation_data, value_time, perp_price_t)
                _, fee_coin, fee_usd = hedge_trade(idx, greeks)
                stop.check_rebalance(value_time, marked - (fee_coin if coin_account else fee_usd))

        if stop is not None and stop.stop_time == value_time and not last_portfolio.empty:
            # Scheduled settlements have already been valued. Convert the
            # remaining marked lots to realised P&L plus actual exit costs.
            adjust_coin, adjust_usd = stop.liquidate(
                value_time, last_portfolio, options_data_dfs, account_specs, settlement_policy, spot_price_t
            )
            if account_specs.portfolio_sizing is PortfolioSizing.REINVESTED_COIN_LEVEL:
                invested_coin_position.iloc[idx] += option_mtm_coin_pnl_t + adjust_coin
            else:
                option_realized_coin_pnl_t += option_mtm_coin_pnl_t + adjust_coin
                option_realized_usd_pnl_t += option_mtm_usd_pnl_t + adjust_usd
            for lot in last_portfolio.itertuples(index=False):
                fills[value_time, "close", lot.trade_id, lot.contract] = lot.num_contracts
            if record_account_portfolio_history_log:
                add_to_portfolio_history_log(account_portfolio_history_log, value_time,
                                             LogType.CLOSE_ACCOUNT, last_portfolio)
            last_portfolio = last_portfolio.iloc[:0]
            option_mtm_coin_pnl_t = option_mtm_usd_pnl_t = 0.0
            coin_value_t = usd_value_t = 0.0
            greeks = None

        if implemented_open_trades is not None:
            for lot in implemented_open_trades.itertuples(index=False):
                fills[value_time, "add", lot.trade_id, lot.contract] = lot.num_contracts
            if entry_log is not None or reconcile:
                pending_entries.append(implemented_open_trades.copy())
            for contract in (implemented_open_trades['contract'].astype(str) if max_stale_option_sessions else ()):
                last_held_valuation[contract] = valuation_data.loc[contract].copy()
                last_held_seen_index[contract] = option_session_index
            if record_account_portfolio_history_log:
                add_to_portfolio_history_log(portfolio_history_log=account_portfolio_history_log,
                                             value_time=value_time,
                                             log_type=LogType.ADD_ACCOUNT,
                                             df=implemented_open_trades)
            # update last_portfolio
            last_portfolio = pd.concat([last_portfolio, implemented_open_trades], axis=0)
            if not historical or reconcile:
                # Include today's signed holdings in the closing balance. The
                # historical NAV deferred entry slippage to the next valuation.
                coin_value_t, usd_value_t, marked_coin, marked_usd = evaluate_portfolio_pnl(
                    valuation_data, last_portfolio, value_time, settlement_policy, spot_price_t
                )
                if not historical:
                    option_mtm_coin_pnl_t = marked_coin
                    option_mtm_usd_pnl_t = marked_usd

        option_value.iloc[idx] = (
            coin_value_t if account_specs.pnl_accounting is PnlAccounting.COIN else usd_value_t
        )

        # 5. add hold portfolio report to history log
        if record_account_portfolio_history_log:
            add_to_portfolio_history_log(portfolio_history_log=account_portfolio_history_log,
                                         value_time=value_time,
                                         log_type=LogType.HOLD_ACCOUNT,
                                         df=last_portfolio.copy())

        # 6. Risk and hedging reflect the final accepted inventory only.
        if greeks is None:
            greeks = position_risk(last_portfolio, valuation_data, value_time, perp_price_t)
        delta_coin_t, delta_usd_t, theta_t, gamma_t, vega_t = greeks

        delta.iloc[idx] = delta_coin_t
        theta.iloc[idx] = theta_t
        gamma.iloc[idx] = gamma_t
        vega.iloc[idx] = vega_t

        # 7. implement delta hedge here using last updated portfolio and current spot spot
        if account_specs.delta_hedging == DeltaHedging.DYNAMIC:
            portfolio_delta_hedge_coin0 = portfolio_delta_hedge_coin.iloc[idx - 1]
            delta_funding_costs_coin_t = funding_pnl(funding_rate.iloc[idx], portfolio_delta_hedge_coin0)
            delta_funding_costs_usd_t = - spot_price_t * portfolio_delta_hedge_coin0 * funding_rate.iloc[idx]
            delta_funding_costs_coin.iloc[idx] = delta_funding_costs_coin_t
            delta_funding_costs_usd.iloc[idx] = delta_funding_costs_usd_t

            target, delta_tr_costs_coin_t, delta_tr_costs_usd_t = hedge_trade(
                idx, greeks, force_flat=stop is not None and stop.stopped
            )
            portfolio_delta_hedge_coin.iloc[idx] = target
            delta_tr_costs_coin.iloc[idx] = delta_tr_costs_coin_t
            delta_tr_costs_usd.iloc[idx] = delta_tr_costs_usd_t
        else:
            delta_tr_costs_coin_t = delta_tr_costs_usd_t = 0.0
            delta_funding_costs_coin_t = delta_funding_costs_usd_t = 0.0

        # Replace the sizing snapshot, always accumulating from the previous
        # timestamp. Unhedged entries incur their actual execution costs too.
        update_pnl_tracking(
            idx_=idx,
            option_realized_coin_pnl_t_=option_realized_coin_pnl_t,
            option_mtm_coin_pnl_t_=option_mtm_coin_pnl_t,
            delta_mtm_coin_pnl_t_=delta_mtm_coin_pnl_t - delta_tr_costs_coin_t + delta_funding_costs_coin_t,
            option_mtm_usd_pnl_t_=option_mtm_usd_pnl_t,
            delta_mtm_usd_usd_t_=delta_mtm_usd_usd_t - delta_tr_costs_usd_t + delta_funding_costs_usd_t,
            option_realized_usd_pnl_t_=option_realized_usd_pnl_t,
            spot_price_t_=spot_price_t,
        )

    # coin
    pnl_coin = pd.concat([cum_option_realised_coin_pnl,
                          option_mtm_coin_pnl,
                          cum_option_total_coin_pnl,
                          cum_delta_coin_pnl,
                          cum_portfolio_total_coin_pnl,
                          portfolio_coin_nav,
                          delta_tr_costs_coin,
                          delta_funding_costs_coin], axis=1)

    # usd
    pnl_usd = pd.concat([cum_option_realised_usd_pnl,
                         option_mtm_usd_pnl,
                         cum_option_total_usd_pnl,
                         cum_delta_usd_pnl,
                         cum_portfolio_total_usd_pnl,
                         portfolio_usd_nav,
                         delta_tr_costs_usd,
                         delta_funding_costs_usd], axis=1)

    # Carry the previous risk observation through gaps in option quotes.
    risk = pd.concat([delta, theta, gamma, vega], axis=1).ffill()

    actions = model_portfolio_history_log if stop is None else stop.actions(model_portfolio_history_log)
    report_data = ReportData(strategy_id=strategy_id,
                             description=description,
                             historical=historical,
                             option_value=option_value if reconcile or not historical else None,
                             model_event_log=execution_log(actions, fills),
                             pnl_coin=pnl_coin,
                             pnl_usd=pnl_usd,
                             risk=risk,
                             invested_coin_position=invested_coin_position,
                             portfolio_delta_hedge_coin=portfolio_delta_hedge_coin,
                             spot_price=spot_price,
                             last_portfolio=last_portfolio,
                             account_specs=account_specs,
                             account_portfolio_history_log=account_portfolio_history_log)
    if stop is not None:
        stop.attach(report_data)
    if reconcile:
        from vol_trading_strats.backtest.account_ledger import reconcile_account

        reconcile_account(report_data, options_data_dfs, pending_entries, settlement_policy,
                          perp_price, funding_rate, realized_funding is not None)
    if entry_log is not None:
        entry_log.extend(pending_entries)
    return report_data


def map_allocated_size_to_portfolio(allocated_size: pd.Series,
                                    current_nav_coin: Optional[float] = None,
                                    current_nav_usd: Optional[float] = None,
                                    trade_level_coin: Optional[float] = None,
                                    trade_level_usd: Optional[float] = None,
                                    spot_reference: Optional[float] = None,
                                    invested_coin_position: float = None,
                                    portfolio_sizing: PortfolioSizing = PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL
                                    ) -> pd.Series:
    """
    apply portfolio_sizing for scale up the positions
    """
    if portfolio_sizing == PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL:
        if trade_level_coin is None:
            raise ValueError(f"need to provide trade_level_coins")
        else:
            portfolio_size = trade_level_coin * allocated_size
    elif portfolio_sizing == PortfolioSizing.COIN_NAV_LEVEL:
        if current_nav_coin is None:
            raise ValueError(f"need to provide trade_level_coins")
        else:
            portfolio_size = current_nav_coin * allocated_size

    elif portfolio_sizing == PortfolioSizing.USD_CONSTANT_TRADE_LEVEL:
        if trade_level_usd is None or spot_reference is None or not np.isfinite(spot_reference) or spot_reference <= 0:
            raise ValueError(f"need to provide trade_level_usd and spot_reference")
        else:
            portfolio_size = (trade_level_usd / spot_reference) * allocated_size
    elif portfolio_sizing == PortfolioSizing.USD_NAV_LEVEL:
        if current_nav_usd is None or spot_reference is None or not np.isfinite(spot_reference) or spot_reference <= 0:
            raise ValueError("need to provide current_nav_usd and a positive spot_reference")
        else:
            portfolio_size = (current_nav_usd / spot_reference) * allocated_size

    elif portfolio_sizing == PortfolioSizing.REINVESTED_COIN_LEVEL:
        if invested_coin_position is None:
            raise ValueError(f"need to provide invested_coin_position")
        else:
            portfolio_size = invested_coin_position * allocated_size

    else:
        raise NotImplementedError(f"{portfolio_sizing}")

    return portfolio_size


def implement_open_trades_for_account_specs(account_specs: AccountSpecs,
                                            added_open_trades: pd.DataFrame,
                                            valuation_data: pd.DataFrame,
                                            current_nav_coin: float,
                                            current_nav_usd: float,
                                            spot_price: float,
                                            invested_coin_position: float,
                                            settlement_policy: OptionSettlementPolicy = OptionSettlementPolicy.CRYPTO_EXPIRY_MARK,
                                            ) -> pd.DataFrame:
    """
    assign sizing and execution costs for new open trades
    using current navs, account_specs and implemented_open_trades data
    """
    # do sizing
    allocated_size = pd.Series(added_open_trades['allocated_size'].to_numpy(), index=added_open_trades['contract'].to_list())
    num_contracts = map_allocated_size_to_portfolio(
        allocated_size=allocated_size,
        current_nav_usd=current_nav_usd,
        current_nav_coin=current_nav_coin,
        trade_level_coin=account_specs.trade_level_coin,
        trade_level_usd=account_specs.trade_level_usd,
        spot_reference=spot_price,
        invested_coin_position=invested_coin_position,
        portfolio_sizing=account_specs.portfolio_sizing)

    # create df with entry data
    valuation_data = valuation_data.loc[valuation_data.index.isin(added_open_trades['contract']), :]
    is_in_valuation_data = added_open_trades['contract'].isin(valuation_data.index)
    if np.any(is_in_valuation_data == False):
        raise ValueError(f"missing valuation data: \n{added_open_trades['contract'].loc[is_in_valuation_data]}")

    if settlement_policy.uses_contract_size:
        contract_sizes = get_position_multipliers(
            valuation_data,
            settlement_policy=settlement_policy,
        ).reindex(num_contracts.index)
        num_contracts = num_contracts.divide(contract_sizes)

    if not account_specs.is_trade_at_bid_ask:
        # OCA 6.1.1 currently falls back to mark. Pin that price even if its
        # midpoint rule changes, keeping OCA's signed premium charge and FX.
        valuation_data = valuation_data.copy()
        for column in (SliceColumn.BID_PRICE, SliceColumn.ASK_PRICE):
            valuation_data[column] = valuation_data[SliceColumn.MARK_PRICE]

    execution_price_coin, execution_price_usd, slippage_coin, slippage_usd \
        = get_contract_execution_price(contract_data=valuation_data,
                                       num_contracts=num_contracts,
                                       is_trade_at_bid_ask=account_specs.is_trade_at_bid_ask,
                                       traded_premium_charge=account_specs.traded_premium_charge)

    # Keep the signed account quantity next to its model allocation.
    loc_idx = added_open_trades.columns.get_loc('allocated_size')
    added_open_trades.insert(loc=loc_idx + 1, column='num_contracts', value=num_contracts.to_numpy())
    added_open_trades.insert(loc=loc_idx + 2, column='execution_price_coin', value=execution_price_coin.to_numpy())
    added_open_trades.insert(loc=loc_idx + 3, column='execution_price_usd', value=execution_price_usd.to_numpy())
    added_open_trades.insert(loc=loc_idx + 4, column='slippage_coin', value=slippage_coin.to_numpy())
    added_open_trades.insert(loc=loc_idx + 5, column='slippage_usd', value=slippage_usd.to_numpy())

    return added_open_trades


def evaluate_portfolio_pnl(valuation_data: pd.DataFrame,
                           portfolio: pd.DataFrame,
                           value_time: pd.Timestamp,
                           settlement_policy: OptionSettlementPolicy = OptionSettlementPolicy.CRYPTO_EXPIRY_MARK,
                           spot_price: Optional[float] = None,
                           ) -> Tuple[float, float, float, float]:
    """
    compute portfolio valuation using valuation_data
    """
    # need to map index as contracts
    num_contracts = pd.Series(portfolio['num_contracts'].to_numpy(), index=portfolio['contract'])
    execution_price_coin = pd.Series(portfolio['execution_price_coin'].to_numpy(), index=portfolio['contract'])
    execution_price_usd = pd.Series(portfolio['execution_price_usd'].to_numpy(), index=portfolio['contract'])

    # map dict of contract_data to dataframe
    # valuation_data = valuation_data.iloc[np.in1d(valuation_data.index, portfolio['contract'], assume_unique=False), :]
    # valuation_data = valuation_data.loc[valuation_data.index.isin(portfolio['contract']), :]
    is_in_valuation_data = portfolio['contract'].isin(valuation_data.index)
    if np.any(is_in_valuation_data == False):
        raise ValueError(f"missing valuation data at {value_time}:\n"
                         f"portfolio={portfolio},\n"
                         f"valuation_data={valuation_data}\n"
                         f"\n{portfolio['contract'].loc[is_in_valuation_data]}")

    valuation_data = valuation_data.loc[valuation_data.index.isin(portfolio['contract']), :]
    # Align every repeated ticker to its lot before arithmetic. Otherwise
    # pandas may join non-unique, differently ordered indexes many-to-many.
    if not num_contracts.index.is_unique:
        valuation_data = valuation_data.reindex(num_contracts.index)
    coin_mark = valuation_data[SliceColumn.MARK_PRICE.value]
    if not np.isfinite(coin_mark).all():
        raise ValueError(f"nan coin_mark:\n {coin_mark}")
    usd_mark = coin_mark.multiply(valuation_data[SliceColumn.USD_MULTIPLIER.value])
    if not np.isfinite(usd_mark).all():
        raise ValueError("Invalid USD option mark")
    if settlement_policy.uses_contract_size:
        if spot_price is None or not np.isfinite(spot_price) or spot_price <= 0.0:
            raise ValueError('cash-accounting valuation requires finite positive spot_price')
        contract_sizes = get_position_multipliers(
            valuation_data,
            settlement_policy=settlement_policy,
        )
        pnl_usd = num_contracts.multiply(contract_sizes).multiply(
            usd_mark.subtract(execution_price_usd)
        ).sum()
        usd_value = num_contracts.multiply(contract_sizes).multiply(usd_mark).sum()
        pnl_coin = pnl_usd / spot_price
        coin_value = usd_value / spot_price
    else:
        pnl_coin = num_contracts.multiply(coin_mark.subtract(execution_price_coin)).sum()
        pnl_usd = num_contracts.multiply(usd_mark.subtract(execution_price_usd)).sum()
        coin_value = num_contracts.multiply(coin_mark).sum()
        usd_value = num_contracts.multiply(usd_mark).sum()
    return coin_value, usd_value, pnl_coin, pnl_usd


def evaluate_portfolio_risk(valuation_data: pd.DataFrame,
                            portfolio: pd.DataFrame,
                            value_time: pd.Timestamp,
                            delta_type: DeltaType = DeltaType.MARKED,
                            perp_price: float = None,
                            settlement_policy: OptionSettlementPolicy = OptionSettlementPolicy.CRYPTO_EXPIRY_MARK,
                            allow_missing_greeks: bool = False,
                            ) -> Tuple[float, float, float, float, float]:
    """
    compute portfolio valuation using valuation_data
    """
    # need to map index as contracts
    num_contracts = pd.Series(portfolio['num_contracts'].to_numpy(), index=portfolio['contract'])

    valuation_data = valuation_data.loc[valuation_data.index.isin(portfolio['contract']), :]
    is_in_valuation_data = portfolio['contract'].isin(valuation_data.index)
    if np.any(is_in_valuation_data == False):
        raise ValueError(f"missing valuation data at {value_time}: \n{portfolio['contract'].loc[is_in_valuation_data]}")

    if not num_contracts.index.is_unique:
        valuation_data = valuation_data.reindex(num_contracts.index)
    underlying_price = valuation_data[SliceColumn.FORWARD_PRICE.value]
    if np.any(pd.isna(underlying_price)):
        raise ValueError(f"nan underlying_price:\n {underlying_price}")

    coin_marks = valuation_data[SliceColumn.MARK_PRICE.value]
    if np.any(pd.isna(coin_marks)):
        raise ValueError(f"nan coin_mark:\n {coin_marks}")

    if delta_type in [DeltaType.MARKED, DeltaType.NET_MARKED]:
        delta_mark = valuation_data[SliceColumn.DELTA.value]
        if np.any(pd.isna(delta_mark)) and not allow_missing_greeks:
            raise ValueError(f"nan delta_mark:\n {delta_mark}")

        if delta_type == DeltaType.NET_MARKED:
            # delta_mark = np.where(np.greater(np.abs(delta_mark), 0.0), delta_mark - coin_marks, delta_mark)
            delta_mark = delta_mark - coin_marks
            delta_mark = pd.Series(delta_mark, index=coin_marks.index)

    elif delta_type == DeltaType.NORMAL:
        delta_mark = {}
        ttms = valuation_data[SliceColumn.TTM.value]
        strikes = valuation_data[SliceColumn.STRIKE.value]
        option_types = valuation_data[SliceColumn.OPTION_TYPE.value]
        for contract, index_price, coin_mark, ttm, strike, option_type in zip(valuation_data.index,
                                                                              underlying_price,
                                                                              coin_marks,
                                                                              ttms,
                                                                              strikes,
                                                                              option_types):
            delta = nor.compute_normal_delta_from_lognormal_vol(ttm=ttm,
                                                                forward=index_price,
                                                                strike=strike,
                                                                given_price=index_price * coin_mark,
                                                                optiontype=option_type,
                                                                discfactor=1.0)
            delta_mark[contract] = delta # - coin_mark if np.abs(delta) > 0.0 else delta
        delta_mark = pd.Series(delta_mark)
    else:
        raise NotImplementedError

    position_units = num_contracts
    if settlement_policy.uses_contract_size:
        position_units = position_units.multiply(
            get_position_multipliers(valuation_data, settlement_policy=settlement_policy)
        )
    if delta_mark.isna().any():
        delta_coin = np.nan
        delta_usd = np.nan
    else:
        delta_coin = position_units.multiply(delta_mark).sum()
        if perp_price is None:
            delta_usd = position_units.multiply(delta_mark.multiply(underlying_price)).sum()
        else:
            delta_usd = position_units.multiply(delta_mark.multiply(perp_price)).sum()

    def weighted_greek(column: SliceColumn) -> float:
        values = valuation_data[column.value]
        if values.isna().any():
            if allow_missing_greeks:
                return np.nan
            raise ValueError(f'nan {column.value}:\n {values}')
        return float(position_units.multiply(values).sum())

    theta = weighted_greek(SliceColumn.THETA)
    gamma = weighted_greek(SliceColumn.GAMMA)
    vega = weighted_greek(SliceColumn.VEGA)
    """
    num_contracts = num_contracts.to_numpy()
    delta_coin = np.nansum(num_contracts*delta_mark.to_numpy())
    delta_usd = np.nansum(num_contracts*(delta_mark.multiply(underlying_price)).to_numpy())
    theta = np.nansum(num_contracts*valuation_data[SliceColumn.THETA.value].to_numpy())
    gamma = np.nansum(num_contracts*valuation_data[SliceColumn.GAMMA.value].to_numpy())
    vega = np.nansum(num_contracts*valuation_data[SliceColumn.VEGA.value].to_numpy())
    """
    return delta_coin, delta_usd, theta, gamma, vega
