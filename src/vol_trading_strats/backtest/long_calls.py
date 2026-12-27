"""Compatibility imports for the original long-call selector and result."""

from .presets import long_calls
from .strategy_results import StrategyResults

LongCallResults = StrategyResults

__all__ = ["LongCallResults", "long_calls"]
