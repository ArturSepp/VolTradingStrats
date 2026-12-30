"""Option portfolio research and account backtesting."""

from importlib import import_module

from .backtest.account import backtest_account_portfolio
from .backtest.leg_selection import Leg
from .backtest.long_calls import LongCallResults
from .backtest.model_portfolio import (
    MODEL_PORTFOLIO_COLUMNS,
    ModelPortfolioError,
    validate_model_portfolio,
)
from .backtest.multi_leg import multi_leg
from .backtest.presets import (
    butterflies,
    call_spreads,
    iron_condors,
    long_calls,
    long_puts,
    long_straddles,
    long_strangles,
    put_spreads,
    risk_reversals,
    short_calls,
    short_puts,
    short_straddles,
    short_strangles,
)
from .backtest.strategy_results import StrategyResults

# Keep selector-only imports independent of the account and reporting stack.
_ACCOUNT_EXPORTS = {
    "AccountRiskPolicy": "account_risk",
    "AccountSpecs": "account_report_data",
    "DeltaHedging": "account_report_data",
    "DeltaType": "account_report_data",
    "PnlAccounting": "account_report_data",
    "PortfolioSizing": "account_report_data",
    "ReportData": "account_report_data",
    "OptionSettlementPolicy": "settlement",
    "backtest_inverse": "inverse",
    "inverse_orders": "inverse",
    "FLOWS": "inverse",
    "Ledger": "inverse",
    "Funding": "funding",
    "Costs": "execution",
    "Price": "execution",
}


def __getattr__(name: str):
    if name not in _ACCOUNT_EXPORTS:
        raise AttributeError(name)
    obj = getattr(import_module(f".backtest.{_ACCOUNT_EXPORTS[name]}", __name__), name)
    globals()[name] = obj
    return obj


__all__ = [
    "MODEL_PORTFOLIO_COLUMNS",
    "AccountRiskPolicy",
    "AccountSpecs",
    "Costs",
    "DeltaHedging",
    "DeltaType",
    "FLOWS",
    "Funding",
    "Ledger",
    "Leg",
    "LongCallResults",
    "ModelPortfolioError",
    "OptionSettlementPolicy",
    "PnlAccounting",
    "PortfolioSizing",
    "Price",
    "ReportData",
    "StrategyResults",
    "backtest_account_portfolio",
    "backtest_inverse",
    "butterflies",
    "call_spreads",
    "inverse_orders",
    "iron_condors",
    "long_calls",
    "long_puts",
    "long_straddles",
    "long_strangles",
    "multi_leg",
    "put_spreads",
    "risk_reversals",
    "short_calls",
    "short_puts",
    "short_straddles",
    "short_strangles",
    "validate_model_portfolio",
]
