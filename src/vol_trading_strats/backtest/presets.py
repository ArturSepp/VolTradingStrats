"""Named single-expiry strategies. All selection and scheduling run in multi_leg.

Shared keywords from multi_leg include max_entry_dte,
exit_dte, dte_interval, min_bid_ask, min_spread, max_spread, capital,
quote_unit and policy. Leg numbers always follow the declared order.
Set exit_dte=0 to hold through expiry. Settlement closes the whole package
at the first observed session at or after expiry, without an exit mark.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal, TypedDict, Unpack

from .leg_selection import Leg, number
from .multi_leg import PortfolioPolicy, multi_leg
from .strategy_results import StrategyResults

if TYPE_CHECKING:
    from option_chain_analytics import OptionsDataDFs


class _Rules(TypedDict, total=False):
    max_entry_dte: int
    exit_dte: int
    dte_interval: int
    min_bid_ask: float
    min_spread: float
    max_spread: float
    capital: float | None
    quote_unit: str
    policy: PortfolioPolicy | None


_Band = Mapping[str, float]
_Direction = Literal["long", "short"]
_Right = Literal["C", "P"]
_SINGLE = {"min": 0.20, "target": 0.30, "max": 0.40}
_BODY = {"min": 0.40, "target": 0.50, "max": 0.60}
_WING = {"min": 0.20, "target": 0.25, "max": 0.30}
_OUTER = {"min": 0.05, "target": 0.10, "max": 0.15}


def _leg(
    right: _Right, ratio: float, delta: _Band | None, strike: float | None, default: _Band
) -> Leg:
    if delta is None and strike is None:
        delta = default
    return Leg(right, ratio, delta=delta, strike=strike)


def _side(direction: _Direction) -> int:
    if direction not in ("long", "short"):
        raise ValueError("direction must be 'long' or 'short'")
    return 1 if direction == "long" else -1


def _opposite(direction: _Direction | None, ratios: tuple[float, float] | None):
    """Resolve the first leg's direction or use an explicit signed pair."""
    if ratios is None:
        side = _side("long" if direction is None else direction)
        return side, -side
    if direction is not None:
        raise ValueError("Choose either direction or signed ratios")
    if not isinstance(ratios, (tuple, list)) or len(ratios) != 2:
        raise ValueError("ratios must contain two signed sizes")
    a, b = (number(x, "ratio") for x in ratios)
    if not (a < 0 < b or b < 0 < a):
        raise ValueError("ratios must have opposite signs")
    return a, b


def _positive(value: float, name: str) -> float:
    # Preserve the input's numeric type, as a directly specified Leg does.
    if number(value, name) <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def long_calls(
    data: OptionsDataDFs,
    *,
    max_entry_dte: int = 60,
    exit_dte: int = 30,
    dte_interval: int = 7,
    leg1_delta: _Band | None = None,
    min_bid_ask: float = 0.0,
    min_spread: float = 0.0,
    max_spread: float | None = None,
    leg1_strike: float | None = None,
    capital: float | None = None,
    quote_unit: str = "native",
    policy: PortfolioPolicy | None = None,
) -> StrategyResults:
    """Buy one call by delta (default 0.30 within 0.20–0.40) or fixed leg1_strike.

    Both quotes must exceed min_bid_ask. Spread bounds are inclusive.
    Select at exit_dte < UTC calendar DTE <= max_entry_dte. For a positive
    exit_dte, use the first observation at or below that DTE before expiry.
    With exit_dte=0, settle at the first observation at or after expiry.
    Without capital, report gross exit_mark / entry_mark - 1. The default
    portfolio enters the longest tenor while flat after the NAV seed.
    See multi_leg for study, account clock and missing-exit conventions.
    """
    return multi_leg(
        data,
        legs=[_leg("C", 1, leg1_delta, leg1_strike, _SINGLE)],
        max_entry_dte=max_entry_dte,
        exit_dte=exit_dte,
        dte_interval=dte_interval,
        min_bid_ask=min_bid_ask,
        min_spread=min_spread,
        max_spread=max_spread,
        capital=capital,
        quote_unit=quote_unit,
        policy=policy,
    )


def short_calls(
    data: OptionsDataDFs,
    *,
    leg1_delta: _Band | None = None,
    leg1_strike: float | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Sell one call by absolute delta (default 0.30) or fixed leg1_strike."""
    return multi_leg(data, legs=[_leg("C", -1, leg1_delta, leg1_strike, _SINGLE)], **rules)


def long_puts(
    data: OptionsDataDFs,
    *,
    leg1_delta: _Band | None = None,
    leg1_strike: float | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Buy one put by absolute delta (default 0.30) or fixed leg1_strike."""
    return multi_leg(data, legs=[_leg("P", 1, leg1_delta, leg1_strike, _SINGLE)], **rules)


def short_puts(
    data: OptionsDataDFs,
    *,
    leg1_delta: _Band | None = None,
    leg1_strike: float | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Sell one put by absolute delta (default 0.30) or fixed leg1_strike."""
    return multi_leg(data, legs=[_leg("P", -1, leg1_delta, leg1_strike, _SINGLE)], **rules)


def _straddle(size, strike):
    if strike is None:
        return [Leg("P", size, atm=True), Leg("C", size, atm=True)]
    return [Leg("P", size, strike=strike), Leg("C", size, anchor=1)]


def long_straddles(
    data: OptionsDataDFs, *, strike: float | None = None, **rules: Unpack[_Rules]
) -> StrategyResults:
    """Buy a put and a call at one jointly selected ATM strike or a specified strike."""
    return multi_leg(data, legs=_straddle(1, strike), **rules)


def short_straddles(
    data: OptionsDataDFs, *, strike: float | None = None, **rules: Unpack[_Rules]
) -> StrategyResults:
    """Sell a put and a call at one jointly selected ATM strike or a specified strike."""
    return multi_leg(data, legs=_straddle(-1, strike), **rules)


def _strangle(size, leg1_delta, leg2_delta):
    return [_leg("P", size, leg1_delta, None, _WING), _leg("C", size, leg2_delta, None, _WING)]


def long_strangles(
    data: OptionsDataDFs,
    *,
    leg1_delta: _Band | None = None,
    leg2_delta: _Band | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Buy a lower-strike put then a higher-strike call, each 25 delta by default."""
    return multi_leg(data, legs=_strangle(1, leg1_delta, leg2_delta), **rules)


def short_strangles(
    data: OptionsDataDFs,
    *,
    leg1_delta: _Band | None = None,
    leg2_delta: _Band | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Sell a lower-strike put then a higher-strike call, each 25 delta by default."""
    return multi_leg(data, legs=_strangle(-1, leg1_delta, leg2_delta), **rules)


def _spread(right, direction, ratios, leg1_delta, leg2_delta, leg1_strike, width):
    a, b = _opposite(direction, ratios)
    first = _leg(right, a, leg1_delta, leg1_strike, _BODY)
    if width is None:
        second = _leg(right, b, leg2_delta, None, _WING)
    else:
        if leg2_delta is not None:
            raise ValueError("Choose width or leg2_delta for the second strike")
        offset = _positive(width, "width") * (1 if right == "C" else -1)
        second = Leg(right, b, anchor=1, offset=offset)
    return [first, second]


def call_spreads(
    data: OptionsDataDFs,
    *,
    direction: _Direction | None = None,
    ratios: tuple[float, float] | None = None,
    leg1_delta: _Band | None = None,
    leg2_delta: _Band | None = None,
    leg1_strike: float | None = None,
    width: float | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Lower then higher call. Default +50D/-25D vertical. Use ratios=(1, -2)
    for a ratio spread, or direction="short" to reverse the 1x1 vertical.
    A positive width fixes the higher strike relative to the lower one.
    """
    legs = _spread("C", direction, ratios, leg1_delta, leg2_delta, leg1_strike, width)
    return multi_leg(data, legs=legs, strike_order="ascending", **rules)


def put_spreads(
    data: OptionsDataDFs,
    *,
    direction: _Direction | None = None,
    ratios: tuple[float, float] | None = None,
    leg1_delta: _Band | None = None,
    leg2_delta: _Band | None = None,
    leg1_strike: float | None = None,
    width: float | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Higher then lower put. Default +50D/-25D vertical. Signed ratios follow
    this order. A positive width fixes the lower strike below the first.
    """
    legs = _spread("P", direction, ratios, leg1_delta, leg2_delta, leg1_strike, width)
    return multi_leg(data, legs=legs, strike_order="descending", **rules)


def risk_reversals(
    data: OptionsDataDFs,
    *,
    leg1_delta: _Band | None = None,
    leg2_delta: _Band | None = None,
    direction: _Direction | None = None,
    ratios: tuple[float, float] | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Call first, put second. Default buy a 25D call and sell a 25D put."""
    a, b = _opposite(direction, ratios)
    legs = [_leg("C", a, leg1_delta, None, _WING), _leg("P", b, leg2_delta, None, _WING)]
    return multi_leg(data, legs=legs, **rules)


def butterflies(
    data: OptionsDataDFs,
    *,
    body_strike: float,
    width: float,
    right: _Right = "C",
    direction: _Direction = "long",
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Equal-width three-strike butterfly. Long means +1, -2, +1 in ascending
    strike order. The QF paper's four-leg volatility butterfly stays in its adapter.
    """
    body = _positive(body_strike, "body_strike")
    step = _positive(width, "width")
    side = _side(direction)
    legs = [
        Leg(right, side, strike=body - step),
        Leg(right, -2 * side, strike=body),
        Leg(right, side, strike=body + step),
    ]
    return multi_leg(data, legs=legs, strike_order="ascending", **rules)


def iron_condors(
    data: OptionsDataDFs,
    *,
    direction: _Direction = "short",
    leg1_delta: _Band | None = None,
    leg2_delta: _Band | None = None,
    leg3_delta: _Band | None = None,
    leg4_delta: _Band | None = None,
    put_strike: float | None = None,
    call_strike: float | None = None,
    put_width: float | None = None,
    call_width: float | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Short by default. Buy the outer 10D options and sell the inner 25D
    options, ordered P/P/C/C by ascending strike. Alternatively specify
    both inner strikes and both positive wing widths in strike units.
    """
    side = _side(direction)
    deltas = (leg1_delta, leg2_delta, leg3_delta, leg4_delta)
    fixed = (put_strike, call_strike, put_width, call_width)
    if any(x is not None for x in fixed):
        if any(x is None for x in fixed) or any(d is not None for d in deltas):
            raise ValueError(
                "Specify both inner strikes and both widths together without delta bands"
            )
        put = _positive(put_strike, "put_strike")
        call = _positive(call_strike, "call_strike")
        legs = [
            Leg("P", -side, strike=put - _positive(put_width, "put_width")),
            Leg("P", side, strike=put),
            Leg("C", side, strike=call),
            Leg("C", -side, strike=call + _positive(call_width, "call_width")),
        ]
    else:
        legs = [
            _leg("P", -side, leg1_delta, None, _OUTER),
            _leg("P", side, leg2_delta, None, _WING),
            _leg("C", side, leg3_delta, None, _WING),
            _leg("C", -side, leg4_delta, None, _OUTER),
        ]
    return multi_leg(data, legs=legs, strike_order="ascending", **rules)
