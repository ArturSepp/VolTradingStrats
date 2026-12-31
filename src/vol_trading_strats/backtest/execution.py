"""Price net option orders and inverse hedge trades with signed charges in coin."""

from dataclasses import KW_ONLY, dataclass
from enum import Enum
from numbers import Real

import numpy as np


class Price(Enum):
    """Choose the inverse option price used for execution or the premium fee base.

    Attributes:
        MARK: Use the supplied mark in coin per underlying unit.
        MID: Use the arithmetic mean of bid and ask in coin per underlying unit.
        SIDE: Cross at the ask for a positive net size and the bid otherwise.
    """
    MARK = "mark"
    MID = "quoted_midpoint"
    SIDE = "cross_spread"


@dataclass(frozen=True)
class Costs:
    """Price inverse trades and compute charges in coin.

    For fee-base price ``P``, the charge per net entry unit is the premium rate times ``P``
    plus the underlying rate, capped when configured. Fees enter the inverse ledger as
    nonpositive flows.

    Attributes:
        fill: Option entry price rule, applied after netting orders by contract.
        fee_base: Independent price rule for the premium charge and the entry cap.
        premium_rate: Nonnegative fraction of the fee-base premium charged per net unit,
            uncapped.
        hedge_rate: Nonnegative fraction of absolute perpetual turnover charged in coin.
        underlying_rate: Flat entry charge per net underlying unit, expressed as a coin
            fraction. For example, 0.00035 is 3.5 bp.
        delivery_rate: Flat coin fraction per net unit at expiry, charged only on positive
            intrinsic value.
        premium_cap: Optional fraction in (0, 1]. Cap the flat entry charge at this fraction of
            the fee-base price and delivery at this fraction of coin intrinsic. ``None``
            disables both caps.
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
        """Return the fill in coin per unit and the signed entry fee in coin for each net
        order. Midpoint and side rules require a valid two-sided quote.
        """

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
        """Return price improvement on a signed hedge trade and the nonpositive fee on its
        absolute size, both in coin.
        """
        return trade * (mark / fill - 1), -np.abs(trade) * self.hedge_rate
