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
    """Replay dated whole-lot decisions on prepared OCA observations.

    Scheduled quote closes use the mark. For contiguous hourly books with end-target funding
    use :func:`~vol_trading_strats.backtest_inverse`.

    Args:
        data: Prepared chain and underlying observations. Crypto hedges use the perpetual.
            Cash-market positions use the contract multiplier.
        model_portfolio: Dated instructions with signed allocations relative to the sizing
            base. Closes preserve the original allocation and precede additions.
        account_specs: Deposit currency, sizing, option fills, fees and hedge settings. All
            openings at a timestamp use the same pre-entry sizing snapshot.
        settlement_policy: Use current provider marks for crypto or a pre-expiry option quote
            for a US index. Stock options settle at intrinsic value from current spot at the
            first account observation at or after expiry.
        account_portfolio_event_freq: QIS account frequency. For example, use ``B`` with hour
            offset 23 for business days at 23:00 UTC. The first observation seeds NAV.
        hour_offset: Optional UTC hour from 0 to 23 for the observation schedule.
        time_period: Optional clock bounds. The default uses the start and end of the data.
        strategy_id: Strategy label carried into the account report.
        description: Description stored alongside the account settings.
        record_account_portfolio_history_log: Save detailed add, hold and close snapshots. The
            executed model log remains available when this is false.
        realized_funding: Decimal rates on the exact hourly clock including a seed. Apply each
            ending-hour rate to the prior dynamic crypto hedge, even across option gaps.
            Positive rates debit longs. Omit for grouped OCA rates.
        use_forward_delta: Convert crypto option delta to USD at each dated forward instead of
            the perpetual mark. In both cases divide the negative USD delta by the perpetual
            price to compute the hedge target.
        max_stale_option_sessions: Maximum subsequent nonempty option sessions for carrying an
            earlier held-contract mark when its quote is absent. Zero disables this fallback.
            Quote fills still need current observations.
        risk_policy: Optional equity stop in deposit currency. A stop closes live lots at
            current marks or configured sides with the premium fee, flattens the hedge and
            blocks future openings. Omit in historical mode.
        historical: Defer entry P&L to the next valuation and exclude ending-interval funding
            from opening sizes. Current replay marks entries immediately and includes that
            accrual in NAV sizing.
        exact_hourly_end: For frequency ``h``, trim observations after the requested end. The
            default trims in current mode and keeps the QIS schedule in historical mode.

    Returns:
        A report with signed executed contract quantities, P&L views in coin and USD, and a
        reconciled ledger in deposit currency. With a stop policy, inspect the risk log and
        rejected events.

    Raises:
        ModelPortfolioError: A lot, quote, settlement or forced exit is invalid.
        TypeError: The account, model, risk policy or a boolean flag has the wrong type.
        ValueError: The clock, account settings, market data or funding are incompatible.
        NotImplementedError: The requested hedge mode is unsupported.
        ArithmeticError: An account balance or risk check fails.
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
