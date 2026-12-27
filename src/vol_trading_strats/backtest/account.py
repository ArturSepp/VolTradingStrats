"""Public model-to-account boundary, independent of any selector or research study."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pandas as pd
    from option_chain_analytics import OptionsDataDFs
    from qis import TimePeriod

    from .account_report_data import AccountSpecs, ReportData
    from .account_risk import AccountRiskPolicy
    from .settlement import OptionSettlementPolicy


def backtest_account_portfolio(
    data: OptionsDataDFs,
    *,
    model_portfolio: pd.DataFrame,
    account_specs: AccountSpecs,
    settlement_policy: OptionSettlementPolicy,
    account_portfolio_event_freq: str,
    hour_offset: int | None = None,
    time_period: TimePeriod | None = None,
    strategy_id: str = "Portfolio",
    description: str = "",
    record_account_portfolio_history_log: bool = False,
    realized_funding: pd.Series | None = None,
    use_forward_delta: bool = False,
    max_stale_option_sessions: int = 0,
    risk_policy: AccountRiskPolicy | None = None,
    historical: bool = False,
    exact_hourly_end: bool | None = None,
) -> ReportData:
    """Replay any dated SS instructions on a prepared OCA panel.

    Specify the settlement policy and QIS clock explicitly. A business-day
    close at 23 UTC uses account_portfolio_event_freq="B", hour_offset=23.
    The first observation seeds NAV. Supply time_period to override the
    data bounds. Hourly replays stop at the exact end by default.

    Mark new positions at entry, with the configured side and premium charge.
    Quote closes use the current mark. Equity expiry uses intrinsic value.
    historical=True reproduces the old deferral of entry P&L until the next
    valuation. Both modes reconcile cash and NAV in the deposit currency.

    Dynamic crypto hedges use the perpetual price for delta conversion unless
    use_forward_delta=True. Supply decimal realized_funding for prior-hedge
    accrual each hour, including option gaps. Omission retains grouped OCA rates.
    Use backtest_inverse for contiguous hourly books with end-target funding.

    risk_policy=None disables stops. AccountRiskPolicy(equity_stop=0.10)
    liquidates on a 10% drawdown from the prior peak closing NAV. Live lots
    use current marks or the configured closing side and pay the premium fee.
    The hedge is unwound and entries stay blocked through the end. Scheduled
    settlements keep their normal treatment. See risk_log and rejected_events.
    Historical replay must run without a risk policy.
    """
    from .backtest_account_portfolio import backtest_account_portfolio as replay

    if (
        not isinstance(account_portfolio_event_freq, str)
        or not account_portfolio_event_freq.strip()
    ):
        raise ValueError("An account clock frequency is required")
    if hour_offset is not None and (type(hour_offset) is not int or not 0 <= hour_offset <= 23):
        raise ValueError("hour_offset must be a UTC hour from 0 to 23 or None")
    if exact_hourly_end is None:
        exact_hourly_end = not historical
    for name, value in (
        ("historical", historical),
        ("use_forward_delta", use_forward_delta),
        ("exact_hourly_end", exact_hourly_end),
        ("record_account_portfolio_history_log", record_account_portfolio_history_log),
    ):
        if not isinstance(value, bool):
            raise TypeError(f"{name} must be a boolean")
    if time_period is None:
        time_period = data.get_start_end_date()
    return replay(
        options_data_dfs=data,
        model_portfolio_history_log=model_portfolio,
        account_specs=account_specs,
        option_strategy=None,
        time_period=time_period,
        account_portfolio_event_freq=account_portfolio_event_freq,
        hour_offset=hour_offset,
        record_account_portfolio_history_log=record_account_portfolio_history_log,
        settlement_policy=settlement_policy,
        max_stale_option_sessions=max_stale_option_sessions,
        use_forward_delta=use_forward_delta,
        exact_hourly_end=exact_hourly_end,
        realized_funding=realized_funding,
        historical=historical,
        strategy_id=strategy_id,
        description=description,
        risk_policy=risk_policy,
        reconcile=True,
    )
