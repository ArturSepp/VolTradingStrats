"""Market-specific option settlement and EOD alignment policies."""

from __future__ import annotations

from enum import Enum
from typing import Tuple

import numpy as np
import pandas as pd
from option_chain_analytics import OptionsDataDFs, SliceColumn


class OptionSettlementPolicy(str, Enum):
    """Select the quote, multiplier and expiry rules for account replay.

    Attributes:
        CRYPTO_EXPIRY_MARK: Use coin marks per underlying unit and a perpetual for dynamic
            hedging. An ordinary close uses a current provider mark before or at expiry.
        US_EQUITY_CASH: Use USD per share times contract size, hedge in shares when enabled and
            charge no funding. Settle intrinsic at the first account observation at or after
            expiry using the stock close. Early exercise is outside this model.
        US_INDEX_OPTION_MARK: Use USD marks scaled by contract size and no hedge. Require a
            current option quote strictly before expiry for a normal close. An index close
            cannot replace a product-specific settlement such as the VIX SOQ.
    """

    CRYPTO_EXPIRY_MARK = 'crypto_expiry_mark'
    US_EQUITY_CASH = 'us_equity_cash'
    US_INDEX_OPTION_MARK = 'us_index_option_mark'

    @property
    def uses_cash_accounting(self) -> bool:
        """Return whether the account values options in USD with the contract multiplier."""
        return self in (
            OptionSettlementPolicy.US_EQUITY_CASH,
            OptionSettlementPolicy.US_INDEX_OPTION_MARK,
        )

    @property
    def uses_contract_size(self) -> bool:
        """Return whether position values and Greeks scale with contract size."""
        return self.uses_cash_accounting

    @property
    def uses_cash_intrinsic_settlement(self) -> bool:
        """Return whether the expiry payment uses intrinsic value from the stock close."""
        return self is OptionSettlementPolicy.US_EQUITY_CASH


def _align_eod_times(
    values: pd.Series | pd.DatetimeIndex,
    *,
    session_timezone: str,
    eod_hour_utc: int,
) -> pd.DatetimeIndex:
    source_times = pd.DatetimeIndex(pd.to_datetime(values, utc=True))
    session_dates = pd.DatetimeIndex(source_times.tz_convert(session_timezone).date)
    aligned_times = session_dates.tz_localize('UTC') + pd.Timedelta(hours=eod_hour_utc)
    if np.any(aligned_times < source_times):
        latest_source = source_times[aligned_times < source_times].max()
        raise ValueError(
            f'eod_hour_utc={eod_hour_utc} precedes source report time {latest_source}'
        )
    return aligned_times


def prepare_options_data_for_backtest(
    options_data_dfs: OptionsDataDFs,
    *,
    settlement_policy: OptionSettlementPolicy,
    eod_hour_utc: int = 23,
    session_timezone: str = 'America/New_York',
) -> OptionsDataDFs:
    """Return data aligned to an explicit, point-in-time-safe backtest clock.

    Crypto data is returned unchanged. Cash-quoted US equity and index EOD
    reports are labelled at ``eod_hour_utc`` on their New York session date.
    The label must not precede either the option or spot report, so the
    transformation cannot introduce look-ahead. A 23:00 UTC label is after the
    ThetaData national EOD option reports throughout US daylight-saving time.
    """
    if settlement_policy is OptionSettlementPolicy.CRYPTO_EXPIRY_MARK:
        return options_data_dfs
    if not settlement_policy.uses_cash_accounting:
        raise NotImplementedError(f'settlement_policy={settlement_policy}')
    if not 0 <= eod_hour_utc <= 23:
        raise ValueError('eod_hour_utc must be between 0 and 23')

    chain_ts = options_data_dfs.chain_ts.copy()
    exchange_time = SliceColumn.EXCHANGE_TIME.value
    chain_ts['_source_exchange_time'] = pd.to_datetime(chain_ts[exchange_time], utc=True)
    chain_ts[exchange_time] = _align_eod_times(
        chain_ts['_source_exchange_time'],
        session_timezone=session_timezone,
        eod_hour_utc=eod_hour_utc,
    )
    chain_ts = chain_ts.sort_values('_source_exchange_time').drop_duplicates(
        [exchange_time, SliceColumn.CONTRACT.value],
        keep='last',
    )
    chain_ts = chain_ts.drop(columns='_source_exchange_time').reset_index(drop=True)
    chain_ts.attrs = options_data_dfs.chain_ts.attrs.copy()
    chain_ts.attrs['backtest_time_convention'] = f'{eod_hour_utc:02d}:00 UTC after EOD reports'

    spot_data = options_data_dfs.spot_data.copy()
    spot_data['_source_exchange_time'] = pd.to_datetime(spot_data.index, utc=True)
    spot_data.index = _align_eod_times(
        spot_data['_source_exchange_time'],
        session_timezone=session_timezone,
        eod_hour_utc=eod_hour_utc,
    )
    spot_data = spot_data.sort_values('_source_exchange_time')
    spot_data = spot_data.loc[~spot_data.index.duplicated(keep='last')]
    spot_data = spot_data.drop(columns='_source_exchange_time')
    spot_data.index.name = exchange_time
    spot_data.attrs = options_data_dfs.spot_data.attrs.copy()
    spot_data.attrs['backtest_time_convention'] = f'{eod_hour_utc:02d}:00 UTC after EOD reports'

    return OptionsDataDFs(
        chain_ts=chain_ts,
        spot_data=spot_data,
        ticker=options_data_dfs.ticker,
    )


def get_position_multipliers(
    valuation_data: pd.DataFrame,
    *,
    settlement_policy: OptionSettlementPolicy,
) -> pd.Series:
    """Return the units represented by each backtest position."""
    if not settlement_policy.uses_contract_size:
        return pd.Series(1.0, index=valuation_data.index)
    multipliers = pd.to_numeric(
        valuation_data[SliceColumn.CONTRACT_SIZE.value],
        errors='coerce',
    )
    if multipliers.isna().any() or np.any(multipliers <= 0.0):
        raise ValueError('cash-quoted option contract_size must be finite and positive')
    return multipliers


def evaluate_cash_intrinsic_settlement(
    portfolio: pd.DataFrame,
    *,
    spot_price: float,
) -> Tuple[float, float, float, float]:
    """Cash-settle US equity options at intrinsic value per share.

    Returns portfolio value and P&L in the legacy coin/USD tuple shape. The
    coin values are USD values translated at settlement spot solely so the
    existing dual-report container remains populated; USD is the authoritative
    accounting currency for this policy.
    """
    if not np.isfinite(spot_price) or spot_price <= 0.0:
        raise ValueError('spot_price must be finite and positive at cash settlement')

    usd_value = 0.0
    usd_pnl = 0.0
    for row in portfolio.itertuples(index=False):
        contract_data = row.contract_data
        strike = float(contract_data[SliceColumn.STRIKE.value])
        option_type = str(contract_data[SliceColumn.OPTION_TYPE.value])
        contract_size = float(contract_data[SliceColumn.CONTRACT_SIZE.value])
        if contract_size <= 0.0 or not np.isfinite(contract_size):
            raise ValueError('US equity option contract_size must be finite and positive')
        if option_type == 'C':
            intrinsic = max(spot_price - strike, 0.0)
        elif option_type == 'P':
            intrinsic = max(strike - spot_price, 0.0)
        else:
            raise ValueError(f'unsupported option_type={option_type!r}')

        quantity = float(row.num_contracts)
        position_value = quantity * contract_size * intrinsic
        usd_value += position_value
        usd_pnl += quantity * contract_size * (intrinsic - float(row.execution_price_usd))

    return usd_value / spot_price, usd_value, usd_pnl / spot_price, usd_pnl
