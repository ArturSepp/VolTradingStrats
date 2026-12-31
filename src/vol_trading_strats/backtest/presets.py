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
    """Buy one call by absolute delta or fixed strike.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        max_entry_dte: Inclusive upper limit on entry tenor in UTC calendar days. Entry
            requires strictly more days than ``exit_dte``.
        exit_dte: UTC calendar days before expiry. For a positive value, try the first session
            from midnight UTC on the due date. A missing mark or an attempt at or after expiry
            blocks further rolls of the selected lot. Zero records settlement at the first
            session at or after exact expiry, without an exit mark.
        dte_interval: Positive width in UTC calendar days of the right-closed entry-tenor bins
            used in the summary.
        leg1_delta: Call absolute delta band as a mapping with keys ``min``, ``target`` and
            ``max``. Default 0.20, 0.30, 0.40.
        min_bid_ask: Strict lower bound on both bid and ask in native premium units.
        min_spread: Inclusive minimum ask minus bid in native premium units. Both bounds allow
            an absolute tolerance of 1e-12. Negative spreads always fail.
        max_spread: Inclusive maximum ask minus bid in the same units. ``None`` leaves the
            width uncapped.
        leg1_strike: Positive fixed call strike in chain strike units, instead of a delta band.
        capital: Positive denominator per package in native premium units. Gross mark return is
            signed mark P&L divided by capital. Without capital, only a single call with ratio
            +1 reports a return, relative to its entry premium.
        quote_unit: Label for native premiums, such as USD per share or BTC per underlying
            unit. It performs no conversion.
        policy: After the first session, called with the UTC timestamp and current candidates
            only when flat and at least one package is feasible. Return ``None`` to pass or
            ``(package_id, positive_multiplier)`` to scale orders. The default picks the
            longest complete expiry at unit scale.

    Returns:
        Call opportunities and the selected schedule. Without capital, a marked close returns
        exit mark divided by entry mark minus one. See :func:`~vol_trading_strats.multi_leg`
        for clock and missing-exit rules.

    Raises:
        ValueError: The strike and delta band conflict or either selector is invalid. Invalid
            chain data or selection rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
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
    """Sell one call by absolute delta or fixed strike.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        leg1_delta: Call absolute delta band as a mapping with keys ``min``, ``target`` and
            ``max``. Default 0.20, 0.30, 0.40.
        leg1_strike: Positive fixed call strike in chain strike units, instead of a delta band.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: The strike and delta band conflict or either selector is invalid. Invalid
            chain data or selection rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
    """
    return multi_leg(data, legs=[_leg("C", -1, leg1_delta, leg1_strike, _SINGLE)], **rules)


def long_puts(
    data: OptionsDataDFs,
    *,
    leg1_delta: _Band | None = None,
    leg1_strike: float | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Buy one put by absolute delta or fixed strike.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        leg1_delta: Put absolute delta band as a mapping with keys ``min``, ``target`` and
            ``max``. Default 0.20, 0.30, 0.40.
        leg1_strike: Positive fixed put strike in chain strike units, instead of a delta band.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: The strike and delta band conflict or either selector is invalid. Invalid
            chain data or selection rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
    """
    return multi_leg(data, legs=[_leg("P", 1, leg1_delta, leg1_strike, _SINGLE)], **rules)


def short_puts(
    data: OptionsDataDFs,
    *,
    leg1_delta: _Band | None = None,
    leg1_strike: float | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Sell one put by absolute delta or fixed strike.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        leg1_delta: Put absolute delta band as a mapping with keys ``min``, ``target`` and
            ``max``. Default 0.20, 0.30, 0.40.
        leg1_strike: Positive fixed put strike in chain strike units, instead of a delta band.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: The strike and delta band conflict or either selector is invalid. Invalid
            chain data or selection rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
    """
    return multi_leg(data, legs=[_leg("P", -1, leg1_delta, leg1_strike, _SINGLE)], **rules)


def _straddle(size, strike):
    if strike is None:
        return [Leg("P", size, atm=True), Leg("C", size, atm=True)]
    return [Leg("P", size, strike=strike), Leg("C", size, anchor=1)]


def long_straddles(
    data: OptionsDataDFs, *, strike: float | None = None, **rules: Unpack[_Rules]
) -> StrategyResults:
    """Buy one put and one call at the same strike and expiry.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        strike: Positive strike in chain units. Omit it to select a common at-the-money strike
            for both legs.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: The specified strike is nonpositive or nonfinite. Invalid chain data or
            selection rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
    """
    return multi_leg(data, legs=_straddle(1, strike), **rules)


def short_straddles(
    data: OptionsDataDFs, *, strike: float | None = None, **rules: Unpack[_Rules]
) -> StrategyResults:
    """Sell one put and one call at the same strike and expiry.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        strike: Positive strike in chain units. Omit it to select a common at-the-money strike
            for both legs.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: The specified strike is nonpositive or nonfinite. Invalid chain data or
            selection rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
    """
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
    """Buy a lower-strike put and a higher-strike call at one expiry.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        leg1_delta: Put absolute delta band as a mapping with keys ``min``, ``target`` and
            ``max``. Default 0.20, 0.25, 0.30.
        leg2_delta: Call absolute delta band as a mapping with keys ``min``, ``target`` and
            ``max``. Default 0.20, 0.25, 0.30.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: A delta band is invalid. Invalid chain data or selection rules also raise
            this error.
        TypeError: The policy is not callable or a keyword is unsupported.
    """
    return multi_leg(data, legs=_strangle(1, leg1_delta, leg2_delta), **rules)


def short_strangles(
    data: OptionsDataDFs,
    *,
    leg1_delta: _Band | None = None,
    leg2_delta: _Band | None = None,
    **rules: Unpack[_Rules],
) -> StrategyResults:
    """Sell a lower-strike put and a higher-strike call at one expiry.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        leg1_delta: Put absolute delta band as a mapping with keys ``min``, ``target`` and
            ``max``. Default 0.20, 0.25, 0.30.
        leg2_delta: Call absolute delta band as a mapping with keys ``min``, ``target`` and
            ``max``. Default 0.20, 0.25, 0.30.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: A delta band is invalid. Invalid chain data or selection rules also raise
            this error.
        TypeError: The policy is not callable or a keyword is unsupported.
    """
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
    """Build a call vertical in ascending strike order.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        direction: Direction of the lower-strike call. The default buys it and sells the other
            leg one for one. Use ``short`` to reverse both signs.
        ratios: Two nonzero weights of opposite sign in declared order, such as ``(1, -2)``.
            Positive buys and negative sells. Omit direction when supplying weights.
        leg1_delta: First call absolute delta band as a mapping with keys ``min``, ``target``
            and ``max``. Default 0.40, 0.50, 0.60.
        leg2_delta: Second call absolute delta band as a mapping with keys ``min``, ``target``
            and ``max``. Default 0.20, 0.25, 0.30.
        leg1_strike: Positive fixed strike for the first call in chain strike units. Omit its
            delta band.
        width: Positive distance in strike units above the first strike. Supply it instead of
            the second delta band.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: The direction, weights, strikes or selectors conflict. Invalid chain data
            or selection rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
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
    """Build a put vertical in descending strike order.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        direction: Direction of the higher-strike put. The default buys it and sells the other
            leg one for one. Use ``short`` to reverse both signs.
        ratios: Two nonzero weights of opposite sign in declared order, such as ``(1, -2)``.
            Positive buys and negative sells. Omit direction when supplying weights.
        leg1_delta: First put absolute delta band as a mapping with keys ``min``, ``target``
            and ``max``. Default 0.40, 0.50, 0.60.
        leg2_delta: Second put absolute delta band as a mapping with keys ``min``, ``target``
            and ``max``. Default 0.20, 0.25, 0.30.
        leg1_strike: Positive fixed strike for the first put in chain strike units. Omit its
            delta band.
        width: Positive distance in strike units below the first strike. Supply it instead of
            the second delta band.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: The direction, weights, strikes or selectors conflict. Invalid chain data
            or selection rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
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
    """Buy a higher-strike call and sell a lower-strike put by default.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        leg1_delta: Call absolute delta band as a mapping with keys ``min``, ``target`` and
            ``max``. Default 0.20, 0.25, 0.30.
        leg2_delta: Put absolute delta band as a mapping with keys ``min``, ``target`` and
            ``max``. Default 0.20, 0.25, 0.30.
        direction: Direction of the call. The default buys it and sells the other leg one for
            one. Use ``short`` to reverse both signs.
        ratios: Two nonzero weights of opposite sign in declared order, such as ``(1, -2)``.
            Positive buys and negative sells. Omit direction when supplying weights.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: A delta band, direction or ratio pair is invalid. Invalid chain data or
            selection rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
    """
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
    """Build a symmetric three-strike butterfly with calls or puts.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        body_strike: Middle exercise price in chain strike units. It must exceed the width.
        width: Positive distance from the body to each wing in strike units.
        right: Use ``C`` for three calls or ``P`` for three puts.
        direction: In increasing strike order, ``long`` uses +1, −2, +1 and ``short`` reverses
            all signs.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Three-leg strategy results. Use :func:`~vol_trading_strats.multi_leg` for the four-leg
        volatility butterfly.

    Raises:
        ValueError: The strikes, width, right or direction are invalid. Invalid chain data or
            selection rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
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
    """Combine two puts and two calls in ascending strike order.

    Args:
        data: Prepared OCA chain observations on a time-zone-aware clock.
        direction: The default ``short`` buys the outer wings and sells the inner options (+1,
            −1, −1, +1). ``long`` reverses the signs.
        leg1_delta: Outer put absolute delta band as a mapping with keys ``min``, ``target``
            and ``max``. Default 0.05, 0.10, 0.15.
        leg2_delta: Inner put absolute delta band as a mapping with keys ``min``, ``target``
            and ``max``. Default 0.20, 0.25, 0.30.
        leg3_delta: Inner call absolute delta band as a mapping with keys ``min``, ``target``
            and ``max``. Default 0.20, 0.25, 0.30.
        leg4_delta: Outer call absolute delta band as a mapping with keys ``min``, ``target``
            and ``max``. Default 0.05, 0.10, 0.15.
        put_strike: Fixed inner put strike in chain units. Supply both inner strikes and both
            widths together without delta bands.
        call_strike: Fixed inner call strike above the inner put in chain units.
        put_width: Positive distance in strike units from the inner put down to a positive
            outer strike.
        call_width: Positive distance in strike units from the inner call up to the outer
            strike.
        **rules: See :func:`~vol_trading_strats.multi_leg` for ``max_entry_dte``, ``exit_dte``,
            ``dte_interval``, ``min_bid_ask``, ``min_spread``, ``max_spread``, ``capital``,
            ``quote_unit`` and ``policy``.

    Returns:
        Strategy results with overlapping observations, selected lots and dated signed
        instructions.

    Raises:
        ValueError: The fixed strikes and widths are incomplete or mixed with bands, or the
            direction, strike order or selectors are invalid. Invalid chain data or selection
            rules also raise this error.
        TypeError: The policy is not callable or a keyword is unsupported.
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
