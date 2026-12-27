"""Price net option orders and inverse hedge trades with signed charges in coin."""

from dataclasses import KW_ONLY, dataclass
from enum import Enum
from numbers import Real

import numpy as np


class Price(Enum):
    MARK = "mark"
    MID = "quoted_midpoint"
    SIDE = "cross_spread"


@dataclass(frozen=True)
class Costs:
    """Inverse execution and fees in coin per unit of underlying.

    Entry costs per net unit are premium_rate times the fee-base price P,
    plus underlying_rate. Delivery costs apply only to positive intrinsic I.
    If supplied, premium_cap limits the latter two rates to fractions of P
    and I respectively. The proportional premium charge remains uncapped.
    Hedge fees are a fraction of absolute perpetual turnover.
    """

    fill: Price
    fee_base: Price
    premium_rate: float
    hedge_rate: float
    _: KW_ONLY
    underlying_rate: float = 0.0
    delivery_rate: float = 0.0
    premium_cap: float | None = None

    def __post_init__(self) -> None:
        for name in ("premium_rate", "hedge_rate", "underlying_rate", "delivery_rate"):
            rate = getattr(self, name)
            if (
                isinstance(rate, bool)
                or not isinstance(rate, Real)
                or not np.isfinite(rate)
                or rate < 0
            ):
                raise ValueError(f"{name} must be finite and nonnegative, got {rate!r}")
        cap = self.premium_cap
        if cap is not None and (
            isinstance(cap, bool) or not isinstance(cap, Real) or not 0 < cap <= 1
        ):
            raise ValueError(f"premium_cap must be in (0, 1], got {cap!r}")

    def _capped_rate(self, rate: float, price: np.ndarray) -> float | np.ndarray:
        """Limit the flat coin rate per unit to the specified fraction of price."""
        if self.premium_cap is None:
            return rate
        return np.minimum(rate, self.premium_cap * price)

    def _delivery_fee(self, size: np.ndarray, intrinsic: np.ndarray) -> np.ndarray:
        """Charge absolute net units at positive coin intrinsic only."""
        rate = self._capped_rate(self.delivery_rate, intrinsic)
        return np.where(intrinsic > 0, -np.abs(size) * rate, 0.0)

    def option(self, size, mark, bid=None, ask=None):
        """Return execution price and signed fee for each net contract order."""

        def quote(rule):
            if rule == Price.MARK:
                return np.asarray(mark)
            if (
                bid is None
                or ask is None
                or not np.all((np.asarray(bid) > 0) & (np.asarray(ask) >= bid) & np.isfinite(ask))
            ):
                raise ValueError("A valid two-sided quote is required")
            if rule == Price.MID:
                return (np.asarray(bid, dtype=float) + ask) / 2
            if rule == Price.SIDE:
                return np.where(np.asarray(size) > 0, ask, bid)
            raise ValueError(rule)

        base = quote(self.fee_base)
        fee = -np.abs(size) * self.premium_rate * base
        if self.underlying_rate:
            fee = fee - np.abs(size) * self._capped_rate(self.underlying_rate, base)
        return quote(self.fill), fee

    def perpetual(self, trade, mark, fill):
        """Signed inverse price improvement and separate hedge fee in coin."""
        return trade * (mark / fill - 1), -np.abs(trade) * self.hedge_rate
