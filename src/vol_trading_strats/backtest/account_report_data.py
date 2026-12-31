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
    """Choose the deposit currency for NAV and cash reconciliation.

    Attributes:
        COIN: Fund in coin. ``get_navs_usd`` converts the deposit at the first retained spot
            and rebased coin P&L at current spot. Reinvested sizing includes the price change
            on the original coins.
        USD: Fund in USD. ``get_navs_coin`` divides the deposit by the first retained spot and
            rebased USD P&L by current spot.
    """
    COIN = 'coin'
    USD = 'usd'


class PortfolioSizing(Enum):
    """Set the base multiplied by each signed allocation at entry.

    For cash-quoted options the engine divides the resulting underlying quantity by contract
    size to obtain contracts.

    Attributes:
        COIN_CONSTANT_TRADE_LEVEL: Fixed underlying quantity in coin, for example to overwrite
            a fixed coin holding.
        COIN_NAV_LEVEL: Current pre-entry coin NAV, reinvesting prior gains and losses.
        USD_CONSTANT_TRADE_LEVEL: Fixed USD exposure divided by current spot in USD per
            underlying unit.
        USD_NAV_LEVEL: Current pre-entry USD NAV divided by current spot, reinvesting gains and
            losses.
        REINVESTED_COIN_LEVEL: Coin holding seeded by the deposit and updated by realised
            option P&L.
    """
    COIN_CONSTANT_TRADE_LEVEL = 1  # constant coin-based exposure (for hedging or overwiting a fixed portfolio of coins)
    COIN_NAV_LEVEL = 2  # initial coin-based NAV is reinvested (ideal for coin based reinvested deposits)
    USD_CONSTANT_TRADE_LEVEL = 3  # constant USD-based exposure, coin exposure at time t is USD_EXPOSURE / BTC_spot(t)
    USD_NAV_LEVEL = 4  # initial USD-based nav is reinvested, coin exposure at time t is USD_EXPOSURE / BTC_spot(t)
    REINVESTED_COIN_LEVEL = 5  # account hold coins


class DeltaType(Enum):
    """Choose the signed option delta used in the account risk calculation.

    Attributes:
        MARKED: Use the quoted signed delta per underlying unit. Cash markets require this
            choice.
        NORMAL: Compute normal-model delta from time to maturity, forward, strike and option
            price at unit discount. The price is the forward times the coin mark.
        NET_MARKED: Subtract the coin option mark from the quoted signed delta before weighting
            positions.
    """
    MARKED = 1
    NORMAL = 2
    NET_MARKED = 3


class DeltaHedging(Enum):
    """Choose how the account offsets signed option delta.

    Attributes:
        NONE: Hold no hedge. The US index option policy requires this mode.
        DYNAMIC: Target the opposite option exposure at rebalancing, in perpetual units for
            crypto or shares for stocks. A configured risk threshold can suppress a trade. The
            crypto hedge stays at zero when both prior hedge and net option delta in underlying
            units are zero.
        STATIC_PV: Reserved mode. Account validation raises ``NotImplementedError``.
    """
    NONE = 1
    DYNAMIC = 2
    STATIC_PV = 3


class AccountSpecs(NamedTuple):
    """Specify one funded account and the rules for sizing and execution.

    Specify only the deposit in the accounting currency. Fixed sizing requires a matching trade
    level. Historical mode also accepts a redundant positive level in that currency for
    variable sizing.

    Attributes:
        pnl_accounting: Currency of the deposit and the reconciled statement. Set the sizing
            mode to match.
        account_id: Account label. The accounting mode determines the currency.
        initial_deposit_coin: Positive opening balance in coin for coin accounting only.
        trade_level_coin: Positive fixed trade base in coin for constant coin sizing.
        initial_deposit_usd: Positive opening balance in USD for USD accounting only.
        trade_level_usd: Positive fixed USD trade base for constant USD sizing.
        portfolio_sizing: Fixed exposure, current NAV or invested coin used to scale each
            signed allocation.
        delta_trc_volume: Nonnegative hedge fee fraction on absolute turnover. A rate of
            0.00035 charges 3.5 bp. USD costs use the hedge price.
        delta_risk_var_limit: Optional nonnegative fraction of the USD trade level. Skip a
            dynamic crypto rebalance below that threshold in volatility-weighted USD exposure.
            Volatility uses a 168-observation span and 8,760 observations per year. Unavailable
            with reinvested coin sizing.
        delta_hedging: Hedge mode for the account. Static present-value hedging is unsupported.
        delta_type: Signed delta convention used before multiplying by position units.
        traded_premium_charge: Optional fraction of the absolute premium in [0, 1). The fee
            applies to entries and forced exits, including side fills.
        is_trade_at_bid_ask: Buy at the ask and sell at the bid on entry and forced exits when
            true. Otherwise use the mark. The premium charge applies independently.
    """
    pnl_accounting: PnlAccounting = PnlAccounting.USD
    account_id: str = 'USD'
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
        """Return ``None`` after validating the account for replay, including copies made with
        ``_replace``. Historical mode permits a redundant trade level in the deposit currency.
        """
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
        """Return a new specification with the supplied field overrides, leaving validation to
        replay.
        """
        obj_dict = obj._asdict()
        obj_dict.update(kwargs)
        return cls(**obj_dict)

    def get_coin_usd_deposit0(self, reference_price: float) -> Tuple[float, float]:
        """Return the initial deposit in coin and USD, in that order, using the reference price
        in USD per coin.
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
        """Return the configured deposit in coin. Fixed coin sizing reads the field directly,
        even before validation.
        """

        if self.portfolio_sizing == PortfolioSizing.COIN_CONSTANT_TRADE_LEVEL:
            # initial deposit is invested into the coin position
            return self.initial_deposit_coin
        else:
            if self.initial_deposit_coin is not None:
                return self.initial_deposit_coin
            else:
                raise ValueError(f"initial_deposit_coin was not passed")

    def get_initial_deposit_usd(self) -> float:
        """Return the configured deposit in USD or raise ``ValueError`` if it is absent."""
        if self.initial_deposit_usd is not None:
            return self.initial_deposit_usd
        else:
            raise ValueError(f"initial_deposit_usd was not passed")

    def get_trade_level_usd(self,
                            spot_price_t: float,
                            current_nav_coin: float,
                            current_nav_usd: float
                            ) -> float:
        """Return fixed or NAV-based exposure in USD, converting coin at current spot.
        Reinvested coin sizing has no USD trade-level implementation.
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
        """Return a description of the fixed coin or USD trade level or the rule for
        reinvesting gains and losses.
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
    """Collect account balances, positions, risk and execution records on the replay clock.

    Attributes:
        strategy_id: Strategy label used with the underlying ticker in reports.
        pnl_coin: NAV and cumulative P&L in coin, with per-observation funding and hedge costs.
        pnl_usd: NAV and cumulative P&L in USD, with per-observation funding and hedge costs.
        risk: Position-weighted Greeks carried forward across gaps. Delta is in underlying
            units. Theta, gamma and vega retain the supplied quote conventions after quantity
            and multiplier scaling.
        invested_coin_position: Underlying coin held directly, including reinvested realised
            option P&L for covered positions.
        portfolio_delta_hedge_coin: Signed hedge after rebalancing, in coin units of the
            perpetual or shares for a stock hedge.
        spot_price: Underlying spot in USD per unit on the account clock.
        last_portfolio: Lots still held at the end of replay, with signed contract counts.
        account_portfolio_history_log: Optional detailed snapshots at account events, including
            signed contracts. Empty when recording is disabled.
        account_specs: Deposit, sizing and execution settings used for the replay.
        description: Strategy description supplied to the account replay.
        model_event_log: Executed whole-lot actions, with signed account contract quantities
            alongside the model allocations. Includes forced closes when applicable.
        account_ledger: Reconciled cash, flows, option and hedge balances, and NAV in deposit
            currency. Hedge quantities are in underlying units.
        option_value: Signed closing value of outstanding options in the deposit currency.
        historical: Whether NAV defers entry P&L until the next valuation.
        risk_policy: Optional drawdown rule used for the replay.
        risk_log: Per-observation floor, reference and tested NAVs in deposit currency,
            decisions and stop status when the rule is active.
        rejected_events: Refused or superseded model rows and their reasons when risk control
            is active.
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
        """Return ``None`` after reconciling executed lots, cash, hedge flows and NAV in the
        deposit currency.
        """
        from vol_trading_strats.backtest.account_ledger import check_accounting

        check_accounting(self)

    def get_strategy_id(self) -> str:
        """Return the underlying ticker and strategy identifier as one label."""
        return f"{self.get_underlying_ticker()} - {self.strategy_id}"

    def get_accounting_currency(self) -> str:
        """Return the deposit currency label, ``USD`` or ``Coin``."""
        if self.account_specs.pnl_accounting == PnlAccounting.USD:
            pnl_accounting = 'USD'
        else:
            pnl_accounting = 'Coin'
        return pnl_accounting

    def get_strategy_account_description(self) -> str:
        """Return the strategy description followed by the account sizing description on a new
        line.
        """
        strat_description = self.description
        account_description = self.account_specs.get_account_description()
        return strat_description + '\n' + account_description

    def get_underlying_ticker(self) -> str:
        """Return the name of the spot price series as the underlying ticker."""
        return str(self.spot_price.name)

    def get_account_portfolio_history_log(self) -> pd.DataFrame:
        """Return the recorded account snapshots stacked with a fresh row index and signed
        contract counts. Requires recorded history.
        """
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
        """Return cumulative P&L in coin, rebased to zero at the first retained observation,
        optionally by component. For reinvested coin, realised option P&L includes
        transfers into the coin holding before sampling and rebasing.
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

            if self.account_specs.portfolio_sizing is PortfolioSizing.REINVESTED_COIN_LEVEL:
                # The ledger moves realised option P&L into invested coins on close.
                if aggregate_options_pnl:
                    column = 'Options'
                else:
                    column = 'cum_option_realised_pnl' if add_option_mtm_pnl else 'cum_option_total_pnl'
                reinvested = self.invested_coin_position - self.account_specs.get_initial_deposit_coin()
                coin_base_pnl[column] += reinvested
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
        """Return cumulative P&L in USD, rebased to zero at the first retained observation,
        optionally by component. Reinvested option proceeds are valued at current spot.
        Only total P&L includes the spot move on the original coin deposit.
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

            if self.account_specs.portfolio_sizing is PortfolioSizing.REINVESTED_COIN_LEVEL:
                column = 'Options' if aggregate_options_pnl else 'cum_option_total_pnl'
                reinvested = self.invested_coin_position - self.account_specs.get_initial_deposit_coin()
                usd_base_pnl[column] += reinvested * self.spot_price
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
        """Return coin NAV from the initial deposit and rebased P&L. For USD funding, divide
        the deposit by the first retained spot and USD P&L by contemporaneous spot. The
        optional spot column includes the full series in USD per unit.
        """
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
        """Return USD NAV from the initial deposit and rebased P&L. For coin funding, use the
        first retained spot for the deposit and current spot for coin P&L. Reinvested coin
        sizing includes the original coins' change in value only in total NAV. Each
        component starts at the deposit valued at the first retained spot. The optional
        spot column includes the full series in USD per unit.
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

            if self.account_specs.portfolio_sizing == PortfolioSizing.REINVESTED_COIN_LEVEL:
                pnl_on_long_coin = (spot_price.to_numpy() - spot_price.iloc[0]) * deposit_coin0
                if with_attribution:
                    navs_usd['Total'] += pnl_on_long_coin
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
        """Return annualised EW volatility of USD NAV log returns as a fraction. The
        calculation assumes hourly rows, uses 24 observations per span day and 8,760 per year,
        then samples daily by default.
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
        """Return a series of invested plus hedge exposure, in USD at spot by default or
        underlying units otherwise. This excludes option delta.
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
        """Return spot in USD per underlying unit over the requested period, sampled daily by
        default.
        """
        spot_price = self.spot_price
        if freq is not None:
            spot_price = qis.df_asfreq(spot_price, freq=freq)
        if time_period is not None:
            spot_price = time_period.locate(spot_price)
        return spot_price

    def get_funding_costs(self) -> Tuple[pd.Series, pd.Series]:
        """Return signed funding flows in coin and USD, in that order. A positive rate debits a
        long hedge.
        """
        delta_funding_costs_coin = self.pnl_coin['delta_funding_costs'].copy()
        delta_funding_costs_usd = self.pnl_usd['delta_funding_costs'].copy()
        return delta_funding_costs_coin, delta_funding_costs_usd

    def get_delta_tr_costs(self) -> Tuple[pd.Series, pd.Series]:
        """Return nonnegative hedge transaction costs in coin and USD, in that order, before
        deduction from P&L.
        """
        delta_tr_costs_coin = self.pnl_coin['delta_tr_costs'].copy()
        delta_tr_costs_usd = self.pnl_usd['delta_tr_costs'].copy()
        return delta_tr_costs_coin, delta_tr_costs_usd

    def get_portfolio_report_df(self) -> pd.DataFrame:
        """Return signed contract counts, strikes and rights for a nonempty last portfolio with
        strike and option type in ``contract_data``. One lot yields a one-row frame and
        multiple lots yield a concatenated series.
        """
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
        """Return the signed sum of the directly invested position and hedge in underlying
        units.
        """
        spot_units = self.portfolio_delta_hedge_coin.add(self.invested_coin_position)
        return spot_units

    def get_portfolio_risk(self,
                           risk: Literal['delta', 'theta', 'gamma', 'vega'] = 'vega',
                           freq: Optional[str] = 'D',
                           time_period: TimePeriod = None
                           ) -> pd.Series:
        """Return the requested position-weighted Greek, daily by default. Delta is in
        underlying units and other Greeks retain the scaled provider convention.
        """
        ps_risk = self.risk[risk]
        if freq is not None:
            ps_risk = qis.df_asfreq(ps_risk, freq=freq)
        if time_period is not None:
            ps_risk = time_period.locate(ps_risk)
        return ps_risk

    def get_nav_with_risk(self) -> pd.DataFrame:
        """Return USD and coin NAV alongside the position Greeks on the original account clock."""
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
        """Return the mean ratio of absolute contracts added to quoted open interest at each
        opening time. Requires additions with ``open_interest`` in the history’s
        ``contract_data``.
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
        """Return annualised premium at each opening. Sum execution price times negative signed
        ``size`` divided by ``ttm`` in years. Sales contribute positively. Requires legacy
        history with ``size``, ``execution_price_coin`` in native premium units and ``ttm`` in
        ``contract_data``.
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

