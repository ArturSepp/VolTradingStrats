"""
the backtested outputs are produced for an account
account report data can be produced by different backtesters of real portfolio data
"""
from __future__ import annotations
import numpy as np
import pandas as pd
from dataclasses import dataclass
from enum import Enum
from typing import NamedTuple, Optional, List, Literal, Union, Tuple
import qis
from qis import TimePeriod

from vol_trading_strats.backtest.account_risk import AccountRiskPolicy
from vol_trading_strats.backtest.generate_model_portfolio import LogType
from option_chain_analytics.option_chain import SliceColumn


class PnlAccounting(Enum):
    """
    COIN: Account is funded in coin deposit, natural NAV is reported in coin P&L,
        when doing USD conversion, the P&L on coin deposit is not counted
    USD: Account is funded with USD deposit, natural NAV is reported in usd P&L,
        when doing coin conversion, the coin p&l on initial usd deposit is not counted
    """
    COIN = 'coin'
    USD = 'usd'


class PortfolioSizing(Enum):
    COIN_CONSTANT_TRADE_LEVEL = 1  # constant coin-based exposure (for hedging or overwiting a fixed portfolio of coins)
    COIN_NAV_LEVEL = 2  # initial coin-based NAV is reinvested (ideal for coin based reinvested deposits)
    USD_CONSTANT_TRADE_LEVEL = 3  # constant USD-based exposure, coin exposure at time t is USD_EXPOSURE / BTC_spot(t)
    USD_NAV_LEVEL = 4  # initial USD-based nav is reinvested, coin exposure at time t is USD_EXPOSURE / BTC_spot(t)
    REINVESTED_COIN_LEVEL = 5  # account hold coins


class DeltaType(Enum):
    MARKED = 1
    NORMAL = 2
    NET_MARKED = 3


class DeltaHedging(Enum):
    NONE = 1
    DYNAMIC = 2
    STATIC_PV = 3


class AccountSpecs(NamedTuple):
    pnl_accounting: PnlAccounting = PnlAccounting.USD
    acount_id: str = 'USD'
    initial_deposit_coin: Optional[float] = None
    trade_level_coin: Optional[float] = None
    initial_deposit_usd: Optional[float] = None
    trade_level_usd: Optional[float] = None
    portfolio_sizing: PortfolioSizing = PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL
    delta_trc_volume: float = 0.0   # tr*traded volume
    delta_risk_var_limit: Optional[float] = None
    delta_hedging: DeltaHedging = DeltaHedging.NONE
    delta_type: DeltaType = DeltaType.MARKED
    traded_premium_charge: float = None
    is_trade_at_bid_ask: bool = False  # this sets here if we trade at bid/ask or we pay traded_premium_charge

    def validate(self, *, historical: bool = False) -> None:
        """Check financial inputs at replay, including copies made with _replace."""
        from vol_trading_strats.backtest.leg_selection import number

        for field, kind in (("pnl_accounting", PnlAccounting), ("portfolio_sizing", PortfolioSizing),
                            ("delta_hedging", DeltaHedging), ("delta_type", DeltaType)):
            if not isinstance(getattr(self, field), kind):
                raise ValueError(f"Invalid {field}")
        if self.delta_hedging is DeltaHedging.STATIC_PV:
            raise NotImplementedError("STATIC_PV is unsupported. Select NONE or DYNAMIC")
        if not isinstance(self.is_trade_at_bid_ask, bool):
            raise TypeError("is_trade_at_bid_ask must be a boolean")
        coin = self.pnl_accounting is PnlAccounting.COIN
        currency, other = ("coin", "usd") if coin else ("usd", "coin")
        deposit = f"initial_deposit_{currency}"
        if number(getattr(self, deposit), deposit) <= 0:
            raise ValueError(f"{deposit} must be positive")
        if getattr(self, f"initial_deposit_{other}") is not None:
            raise ValueError("Specify only the deposit in the accounting currency")
        sizing = self.portfolio_sizing
        usd_sizing = sizing in (PortfolioSizing.USD_CONSTANT_TRADE_LEVEL, PortfolioSizing.USD_NAV_LEVEL)
        if coin == usd_sizing:
            raise ValueError("portfolio_sizing must match the accounting currency")
        level = f"trade_level_{currency}"
        value = getattr(self, level)
        if getattr(self, f"trade_level_{other}") is not None:
            raise ValueError("The trade level must match the accounting currency")
        fixed = sizing in (PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL, PortfolioSizing.USD_CONSTANT_TRADE_LEVEL)
        # Archived NAV specifications supplied a redundant, same-currency level.
        if not fixed and value is not None and not historical:
            raise ValueError("NAV and reinvested sizing do not use a fixed trade level")
        if (fixed or value is not None) and number(value, level) <= 0:
            raise ValueError(f"{level} must be positive")
        if number(self.delta_trc_volume, "delta_trc_volume") < 0:
            raise ValueError("delta_trc_volume must be nonnegative")
        if self.traded_premium_charge is not None and not 0 <= number(
            self.traded_premium_charge, "traded_premium_charge"
        ) < 1:
            raise ValueError("traded_premium_charge must be in [0, 1)")
        if self.delta_risk_var_limit is not None:
            if number(self.delta_risk_var_limit, "delta_risk_var_limit") < 0:
                raise ValueError("delta_risk_var_limit must be nonnegative")
            if self.delta_hedging is not DeltaHedging.DYNAMIC or sizing is PortfolioSizing.REINVESTED_COIN_LEVEL:
                raise ValueError("delta_risk_var_limit requires a supported dynamic hedge")

    @classmethod
    def copy(cls, obj: AccountSpecs, **kwargs) -> AccountSpecs:
        obj_dict = obj._asdict()
        obj_dict.update(kwargs)
        return cls(**obj_dict)

    def get_coin_usd_deposit0(self, reference_price: float) -> Tuple[float, float]:
        """
        given reference price compute the deposit
        """
        if self.pnl_accounting == PnlAccounting.COIN:
            coin_deposit0 = self.initial_deposit_coin
            usd_deposit0 = coin_deposit0 * reference_price
        elif self.pnl_accounting == PnlAccounting.USD:
            usd_deposit0 = self.initial_deposit_usd
            coin_deposit0 = usd_deposit0 / reference_price
        else:
            raise NotImplementedError(f"{self.pnl_accounting}")
        return coin_deposit0, usd_deposit0

    def get_initial_deposit_coin(self) -> float:

        if self.portfolio_sizing == PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL:
            # initial deposit is invested into the coin position
            return self.initial_deposit_coin
        else:
            if self.initial_deposit_coin is not None:
                return self.initial_deposit_coin
            else:
                raise ValueError(f"initial_deposit_coin was not passed")

    def get_initial_deposit_usd(self) -> float:
        if self.initial_deposit_usd is not None:
            return self.initial_deposit_usd
        else:
            raise ValueError(f"initial_deposit_usd was not passed")

    def get_trade_level_usd(self,
                            spot_price_t: float,
                            current_nav_coin: float,
                            current_nav_usd: float
                            ) -> float:
        """
        apply portfolio_sizing for scale up the positions
        """
        if self.portfolio_sizing == PortfolioSizing.USD_CONSTANT_TRADE_LEVEL:
            if self.trade_level_usd is None:
                raise ValueError(f"need to provide trade_level_usd")
            else:
                trade_level_usd = self.trade_level_usd
        elif self.portfolio_sizing == PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL:
            if self.trade_level_coin is None:
                raise ValueError(f"need to provide trade_level_coins")
            else:
                trade_level_usd = self.trade_level_coin * spot_price_t
        elif self.portfolio_sizing == PortfolioSizing.COIN_NAV_LEVEL:
            trade_level_usd = current_nav_coin * spot_price_t
        elif self.portfolio_sizing == PortfolioSizing.USD_NAV_LEVEL:
            trade_level_usd = current_nav_usd
        else:
            raise NotImplementedError(f"{self.portfolio_sizing}")
        return trade_level_usd

    def get_account_description(self) -> str:
        """
        apply portfolio_sizing for scale up the positions
        """
        if self.portfolio_sizing == PortfolioSizing.USD_CONSTANT_TRADE_LEVEL:
            account_description = f"Trade level for each roll is {self.trade_level_usd:,.0f} USD," \
                                  f" profits are not reinvested."
        elif self.portfolio_sizing == PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL:
            account_description = f"Trade level for each roll is {self.trade_level_coin:,.0f} Coin units, " \
                                  f"profits are not reinvested."
        elif self.portfolio_sizing == PortfolioSizing.COIN_NAV_LEVEL:
            account_description = f"Trade level for each roll equals strategy Coin NAV," \
                                  f" profits are reinvested."
        elif self.portfolio_sizing == PortfolioSizing.USD_NAV_LEVEL:
            account_description = f"Trade level for each roll equals strategy USD NAV," \
                                  f" profits are reinvested."
        elif self.portfolio_sizing == PortfolioSizing.REINVESTED_COIN_LEVEL:
            account_description = f"Trade level for each roll equals strategy coin exposure," \
                                  f" profits are reinvested."
        else:
            raise NotImplementedError(f"{self.portfolio_sizing}")
        return account_description


@dataclass
class ReportData:
    """
    to systematize outputs for backtest report
    """
    strategy_id: str
    pnl_coin: pd.DataFrame
    pnl_usd: pd.DataFrame
    risk: pd.DataFrame
    invested_coin_position: pd.Series
    portfolio_delta_hedge_coin: pd.Series
    spot_price: pd.Series
    last_portfolio: pd.DataFrame
    account_portfolio_history_log: List[pd.DataFrame]
    account_specs: AccountSpecs
    description: str = ''
    model_event_log: Optional[pd.DataFrame] = None

    # The independent account statement uses the native accounting currency.
    account_ledger: Optional[pd.DataFrame] = None
    option_value: Optional[pd.Series] = None
    historical: bool = True
    risk_policy: Optional[AccountRiskPolicy] = None
    risk_log: Optional[pd.DataFrame] = None
    rejected_events: Optional[pd.DataFrame] = None

    def check_accounting(self) -> None:
        """Recheck every public replay event against the signed books and P&L."""
        from vol_trading_strats.backtest.account_ledger import check_accounting

        check_accounting(self)

    def get_strategy_id(self) -> str:
        return f"{self.get_underlying_ticker()} - {self.strategy_id}"

    def get_accounting_currency(self) -> str:
        if self.account_specs.pnl_accounting == PnlAccounting.USD:
            pnl_accounting = 'USD'
        else:
            pnl_accounting = 'Coin'
        return pnl_accounting

    def get_strategy_account_description(self) -> str:
        strat_description = self.description
        account_description = self.account_specs.get_account_description()
        return strat_description + '\n' + account_description

    def get_underlying_ticker(self) -> str:
        return str(self.spot_price.name)

    def get_account_portfolio_history_log(self) -> pd.DataFrame:
        df = pd.concat(self.account_portfolio_history_log, axis=0)
        df = df.reset_index(drop=True)
        return df

    def get_coin_base_pnl(self,
                          with_attribution: bool = False,
                          add_option_mtm_pnl: bool = False,
                          aggregate_options_pnl: bool = True,
                          time_period: TimePeriod = None,
                          freq: Optional[str] = 'D'
                          ) -> Union[pd.DataFrame, pd.Series]:
        """
        compute the base level of pnl starting from 0
        """
        if with_attribution:
            if aggregate_options_pnl:  # baseline for reporting
                coin_base_pnl = self.pnl_coin[['portfolio_nav', 'cum_option_total_pnl', 'cum_delta_pnl']].copy()
                coin_base_pnl = coin_base_pnl.rename({'portfolio_nav': 'Total',
                                                      'cum_option_total_pnl': 'Options',
                                                      'cum_delta_pnl': 'Delta Hedge'}, axis=1)
            elif add_option_mtm_pnl:
                coin_base_pnl = self.pnl_coin[['portfolio_nav', 'cum_option_realised_pnl', 'option_mtm_pnl', 'cum_delta_pnl']].copy()

            else:
                coin_base_pnl = self.pnl_coin[['portfolio_nav', 'cum_option_total_pnl', 'cum_delta_pnl']].copy()
        else:
            coin_base_pnl = self.pnl_coin['portfolio_nav'].copy()

        if freq is not None:
            coin_base_pnl = qis.df_asfreq(coin_base_pnl, freq=freq)
        if time_period is not None:
            coin_base_pnl = time_period.locate(coin_base_pnl)
        coin_base_pnl = coin_base_pnl - coin_base_pnl.iloc[0]
        return coin_base_pnl

    def get_usd_base_pnl(self,
                         with_attribution: bool = False,
                         add_option_mtm_pnl: bool = False,
                         aggregate_options_pnl: bool = True,
                         time_period: TimePeriod = None,
                         freq: Optional[str] = 'D'
                         ) -> Union[pd.DataFrame, pd.Series]:
        """
        compute the base level of pnl starting from 0
        """
        if with_attribution:
            if aggregate_options_pnl:
                usd_base_pnl = self.pnl_usd[['portfolio_nav', 'cum_option_total_pnl', 'cum_delta_pnl']].copy()
                usd_base_pnl = usd_base_pnl.rename({'portfolio_nav': 'Total',
                                                    'cum_option_total_pnl': 'Options',
                                                    'cum_delta_pnl': 'Delta Hedge'}, axis=1)
            elif add_option_mtm_pnl:
                usd_base_pnl = self.pnl_usd[['portfolio_nav', 'cum_option_total_pnl', 'option_mtm_pnl', 'cum_delta_pnl']].copy()

            else:
                usd_base_pnl = self.pnl_usd[['portfolio_nav', 'cum_option_total_pnl', 'cum_delta_pnl']].copy()
        else:
            usd_base_pnl = self.pnl_usd['portfolio_nav'].copy()

        if freq is not None:
            usd_base_pnl = qis.df_asfreq(usd_base_pnl, freq=freq)
        if time_period is not None:
            usd_base_pnl = time_period.locate(usd_base_pnl)
        usd_base_pnl = usd_base_pnl - usd_base_pnl.iloc[0]
        return usd_base_pnl

    def get_navs_coin(self,
                      with_attribution: bool = False,
                      add_spot: bool = False,
                      time_period: TimePeriod = None,
                      freq: Optional[str] = 'D'
                      ) -> Union[pd.DataFrame, pd.Series]:
        spot_price = self.get_spot_price(time_period=time_period, freq=freq)

        if self.account_specs.pnl_accounting == PnlAccounting.COIN:
            deposit_coin0 = self.account_specs.get_initial_deposit_coin()
            pnl_coin = self.get_coin_base_pnl(with_attribution=with_attribution, time_period=time_period, freq=freq)
            navs_coin = deposit_coin0 + pnl_coin

        elif self.account_specs.pnl_accounting == PnlAccounting.USD:
            deposit_usd0 = self.account_specs.get_initial_deposit_usd()
            deposit_coin0 = deposit_usd0 / spot_price.iloc[0]
            pnl_usd = self.get_usd_base_pnl(with_attribution=with_attribution, time_period=time_period, freq=freq)
            if with_attribution:
                navs_coin = deposit_coin0 + pnl_usd.divide(qis.np_array_to_df_columns(a=spot_price.to_numpy(), ncols=len(pnl_usd.columns)))
            else:
                navs_coin = deposit_coin0 + pnl_usd.divide(spot_price.to_numpy())

        else:
            raise NotImplementedError(f"{self.account_specs.pnl_accounting}")

        if add_spot:
            navs_coin = pd.concat([self.spot_price, navs_coin], axis=1)

        return navs_coin

    def get_navs_usd(self,
                     with_attribution: bool = False,
                     add_spot: bool = False,
                     time_period: TimePeriod = None,
                     freq: Optional[str] = 'D'
                     ) -> Union[pd.DataFrame, pd.Series]:
        """
        for self.account_specs.pnl_accounting == PnlAccounting.COIN:
                NAV p&l in usd = coindeposit0*S_0 + (option_p&l + hedge_p&l)*S_t
                = coindeposit0*S_0 + (NAV coin - coindeposit0)*S_t
        for self.account_specs.pnl_accounting == PnlAccounting.USD:
                NAV usd = usddeposit0 + option_p&l_usd + hedge_p&l_usd
        """
        spot_price = self.get_spot_price(time_period=time_period, freq=freq)

        if self.account_specs.pnl_accounting == PnlAccounting.COIN:
            deposit_coin0 = self.account_specs.get_initial_deposit_coin()
            deposit_usd0 = spot_price.iloc[0] * deposit_coin0

            pnl_coin = self.get_coin_base_pnl(with_attribution=with_attribution, time_period=time_period, freq=freq)
            if with_attribution:
                navs_usd = deposit_usd0 + pnl_coin.multiply(qis.np_array_to_df_columns(a=spot_price.to_numpy(), ncols=len(pnl_coin.columns)))
            else:
                navs_usd = deposit_usd0 + pnl_coin.multiply(spot_price.to_numpy())

            # for covered positions we need to account for p&l on invested position
            if self.account_specs.portfolio_sizing == PortfolioSizing.REINVESTED_COIN_LEVEL:
                pnl_on_long_coin = (spot_price.to_numpy()-spot_price[0]) * deposit_coin0
                if with_attribution:
                    navs_usd['portfolio_nav'] += pnl_on_long_coin
                else:
                    navs_usd += pnl_on_long_coin

        elif self.account_specs.pnl_accounting == PnlAccounting.USD:
            deposit_usd0 = self.account_specs.get_initial_deposit_usd()
            pnl_usd = self.get_usd_base_pnl(with_attribution=with_attribution, time_period=time_period, freq=freq)
            navs_usd = deposit_usd0 + pnl_usd

        else:
            raise NotImplementedError(f"{self.account_specs.pnl_accounting}")

        if add_spot:
            navs_usd = pd.concat([self.spot_price, navs_usd], axis=1)

        return navs_usd

    def get_usd_nav_vol(self,
                        time_period: TimePeriod = None,
                        freq: Optional[str] = 'D',
                        span: int = 7,  # default is weekly hourly vol
                        ) -> pd.Series:
        """
        get volatility of navs
        default freq is hourly
        """
        pnl_usd = self.get_navs_usd(with_attribution=False, add_spot=False, freq=None)
        log_returns = qis.to_returns(pnl_usd, is_log_returns=True)
        af = 365 * 24  # hourly crypto returns, including weekends
        pnl_vol = qis.compute_ewm_vol(data=log_returns, span=span*24,
                                      mean_adj_type=qis.MeanAdjType.EWMA, annualize=True, annualization_factor=af).rename('Strategy 1w rolling ewma vol')
        if freq is not None:
            pnl_vol = qis.df_asfreq(pnl_vol, freq=freq)
        if time_period is not None:
            pnl_vol = time_period.locate(pnl_vol)
        return pnl_vol

    def get_position_delta_exposures(self,
                                     time_period: TimePeriod = None,
                                     freq: Optional[str] = 'D',
                                     is_usd_pnl: bool = True
                                     ) -> pd.DataFrame:
        """
        add invested and hedged delta
        convert to usd exposure
        """
        hold_units = self.get_spot_position_units()
        if is_usd_pnl:
            delta_exposures = hold_units.multiply(self.spot_price.to_numpy()).rename('Hedged USD Delta Exposures')
        else:
            delta_exposures = hold_units.rename('Hedged Coin Exposures')
        if freq is not None:
            delta_exposures = qis.df_asfreq(delta_exposures, freq=freq)
        if time_period is not None:
            delta_exposures = time_period.locate(delta_exposures)
        return delta_exposures

    def get_spot_price(self,
                       time_period: TimePeriod = None,
                       freq: Optional[str] = 'D'
                       ) -> pd.Series:
        spot_price = self.spot_price
        if freq is not None:
            spot_price = qis.df_asfreq(spot_price, freq=freq)
        if time_period is not None:
            spot_price = time_period.locate(spot_price)
        return spot_price

    def get_funding_costs(self) -> Tuple[pd.Series, pd.Series]:
        delta_funding_costs_coin = self.pnl_coin['delta_funding_costs'].copy()
        delta_funding_costs_usd = self.pnl_usd['delta_funding_costs'].copy()
        return delta_funding_costs_coin, delta_funding_costs_usd

    def get_delta_tr_costs(self) -> Tuple[pd.Series, pd.Series]:
        delta_tr_costs_coin = self.pnl_coin['delta_tr_costs'].copy()
        delta_tr_costs_usd = self.pnl_usd['delta_tr_costs'].copy()
        return delta_tr_costs_coin, delta_tr_costs_usd

    def get_portfolio_report_df(self) -> pd.DataFrame:
        portfolio_reports = []
        for num_contracts, contract_data in zip(self.last_portfolio['num_contracts'], self.last_portfolio['contract_data']):
            portfolio_reports.append(pd.Series({'sizes': num_contracts,
                                               SliceColumn.STRIKE: contract_data[SliceColumn.STRIKE.value],
                                               SliceColumn.OPTION_TYPE: contract_data[SliceColumn.OPTION_TYPE.value]}))
        if len(portfolio_reports) == 1:  # transpose to one-row df
            portfolio_report = portfolio_reports[0].to_frame().T
        else:
            portfolio_report = pd.concat(portfolio_reports, axis=0)
        return portfolio_report

    def get_spot_position_units(self) -> pd.Series:
        """
        return sum of invested and delta position
        """
        spot_units = self.portfolio_delta_hedge_coin.add(self.invested_coin_position)
        return spot_units

    def get_portfolio_risk(self,
                           risk: Literal['delta', 'theta', 'gamma', 'vega'] = 'vega',
                           freq: Optional[str] = 'D',
                           time_period: TimePeriod = None
                           ) -> pd.Series:
        """
        return risk
        """
        ps_risk = self.risk[risk]
        if freq is not None:
            ps_risk = qis.df_asfreq(ps_risk, freq=freq)
        if time_period is not None:
            ps_risk = time_period.locate(ps_risk)
        return ps_risk

    def get_nav_with_risk(self) -> pd.DataFrame:
        ps_risk = self.risk
        nav_usd = self.get_navs_usd(with_attribution=False,
                                    add_spot=False,
                                    time_period=None,
                                    freq=None).rename('NAV USD')
        nav_coin = self.get_navs_coin(with_attribution=False,
                                      add_spot=False,
                                      time_period=None,
                                      freq=None).rename('NAV COIN')
        df = pd.concat([nav_usd, nav_coin, ps_risk], axis=1)
        return df

    def get_added_contracts_oi_participation(self, time_period: TimePeriod = None) -> pd.Series:
        """
        add how much oi each contract gets
        """
        df = self.get_account_portfolio_history_log()
        added_trades = df.groupby('log_type_account').get_group(LogType.ADD_ACCOUNT)
        added_trades_ts = added_trades.groupby('timestamp')
        oi_participation = {}
        for timestamp, df in added_trades_ts:
            oi = np.array([this['open_interest'] for this in df['contract_data']])
            sizes = np.abs(df['num_contracts'])
            # compute the average per constract
            oi_participation[timestamp] = np.nanmean(sizes.divide(oi))
        oi_participation = pd.Series(oi_participation).rename('Avg OI participation')
        if time_period is not None:
            oi_participation = time_period.locate(oi_participation)
        return oi_participation

    def get_added_contracts_roll_apr(self, time_period: TimePeriod = None) -> pd.Series:
        """
        add how much oi each contract gets
        """
        df = self.get_account_portfolio_history_log()
        added_trades = df.groupby('log_type_account').get_group(LogType.ADD_ACCOUNT)
        added_trades_ts = added_trades.groupby('timestamp')
        apr = {}
        for timestamp, df in added_trades_ts:
            ttm = np.array([this['ttm'] for this in df['contract_data']])
            sizes = df['size'].to_numpy()
            premium = df['execution_price_coin']
            roll_aprs = premium / ttm
            # sell counts as +, buy counts as -
            weighted_apr = -roll_aprs*sizes
            apr[timestamp] = np.nansum(weighted_apr)
        apr = pd.Series(apr).rename('Roll APR')
        if time_period is not None:
            apr = time_period.locate(apr)
        return apr

