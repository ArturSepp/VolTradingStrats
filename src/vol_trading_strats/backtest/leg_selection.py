"""Validate option legs and solve their strike constraints on one expiry slice."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import isclose, isfinite
from numbers import Real
from statistics import median
from types import MappingProxyType
from typing import Literal

import pandas as pd


def number(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


@dataclass(frozen=True)
class Leg:
    """Specify one signed option leg with exactly one strike selector.

    Attributes:
        right: Option right, either ``C`` for a call or ``P`` for a put.
        ratio: Finite, nonzero weight per package. Positive buys the option and negative sells
            it. Account sizing converts this weight to contracts.
        delta: Absolute delta band with keys ``min``, ``target`` and ``max`` in increasing
            order with ties allowed, all in [0, 1]. A put quote contributes its negated signed
            delta.
        atm: Target the nearest feasible strike at the observation and expiry. Take the median
            positive finite value in the first usable field among ``forward_price``,
            ``underlying_price``, ``index_price`` and ``spot_price``, then fall back to the
            current spot close. An ATM put and call share a strike.
        strike: Fixed positive exercise price in the chain’s strike units.
        anchor: One-based index of an earlier leg whose selected strike sets this leg’s
            reference.
        offset: Signed difference from the anchor in strike units. Zero shares its strike and,
            for the same right, repeats its ticker as a separate lot.
    """

    right: Literal["C", "P"]
    ratio: float
    delta: Mapping[str, float] | None = field(default=None, kw_only=True)
    atm: bool = field(default=False, kw_only=True)
    strike: float | None = field(default=None, kw_only=True)
    anchor: int | None = field(default=None, kw_only=True)
    offset: float = field(default=0.0, kw_only=True)

    def __post_init__(self):
        if self.right not in ("C", "P"):
            raise ValueError("right must be C or P")
        if number(self.ratio, "ratio") == 0:
            raise ValueError("ratio must be nonzero")
        if not isinstance(self.atm, bool):
            raise TypeError("atm must be a boolean")
        if (
            sum(
                (self.atm, self.strike is not None, self.anchor is not None, self.delta is not None)
            )
            != 1
        ):
            raise ValueError("Specify exactly one selector per leg")
        if self.delta is not None:
            names = ("min", "target", "max")
            if not isinstance(self.delta, Mapping) or set(self.delta) != set(names):
                raise ValueError("delta requires min, target and max")
            bounds = {k: number(self.delta[k], k) for k in names}
            if not 0 <= bounds["min"] <= bounds["target"] <= bounds["max"] <= 1:
                raise ValueError("Absolute delta requires 0 <= min <= target <= max <= 1")
            object.__setattr__(self, "delta", MappingProxyType(bounds))
        if self.strike is not None and number(self.strike, "strike") <= 0:
            raise ValueError("strike must be positive")
        if self.anchor is not None and (type(self.anchor) is not int or self.anchor < 1):
            raise ValueError("anchor must be a positive one-based leg number")
        if number(self.offset, "offset") != 0 and self.anchor is None:
            raise ValueError("offset requires an anchor")


def _equal(a: float, b: float) -> bool:
    return isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)


@dataclass(frozen=True)
class CompiledLeg:
    spec: Leg
    # Relation to each prior strike, in declaration order. Zero is an explicit link.
    relations: tuple[int, ...]


def compile_legs(legs: Sequence[Leg], strike_order: str) -> tuple[CompiledLeg, ...]:
    """Validate dependencies and any order implied by fixed strikes or linked widths."""
    if not isinstance(legs, Sequence) or not legs:
        raise ValueError("Supply a nonempty sequence of Leg objects")
    if strike_order not in ("ascending", "descending"):
        raise ValueError("strike_order must be ascending or descending")
    roots = []
    compiled = []
    for i, leg in enumerate(legs):
        if not isinstance(leg, Leg):
            raise TypeError("Each leg must be a Leg. Only one common expiry is supported")
        if leg.anchor is not None:
            if leg.anchor > i:
                raise ValueError("An anchor must refer to an earlier leg")
            root, base = roots[leg.anchor - 1]
            position = base + leg.offset
        elif leg.strike is not None:
            root, position = "fixed", leg.strike
        else:
            root, position = "atm" if leg.atm else i, 0.0
        if root == "fixed" and position <= 0:
            raise ValueError("Linked strike must be positive")
        relations = []
        for j, (previous_root, previous_pos) in enumerate(roots):
            prior = legs[j]
            same_right = prior.right == leg.right
            if same_right:
                relation = 1 if strike_order == "ascending" else -1
            else:
                relation = 1 if leg.right == "C" else -1
            if root == previous_root:
                if _equal(position, previous_pos):
                    linked = leg.anchor is not None and leg.offset == 0
                    joint_atm = leg.atm and prior.atm and not same_right
                    if not (linked or joint_atm):
                        raise ValueError("Use a zero-offset anchor to share a strike")
                    relation = 0
                elif (position - previous_pos) * relation < 0:
                    raise ValueError("Strike order conflicts with the proposed legs or widths")
            relations.append(relation)
        roots.append((root, position))
        compiled.append(CompiledLeg(leg, tuple(relations)))
    return tuple(compiled)


def _atm_reference(group: pd.DataFrame, spot: float | None) -> tuple[float | None, str | None]:
    """Use the dated expiry forward, then an observed index or spot at this session."""
    forwards = ("forward_price", "underlying_price")
    for col in (*forwards, "index_price", "spot_price"):
        if col in group:
            values = [float(x) for x in group[col] if isfinite(x) and x > 0]
            if values:
                return median(values), None if col in forwards else col
    if isinstance(spot, Real) and isfinite(spot) and spot > 0:
        return float(spot), "spot_close"
    return None, "missing_atm_reference"


def _distance(leg, quote, reference):
    if quote.optiontype != leg.right:
        return None
    if leg.delta is not None:
        magnitude = quote.delta if leg.right == "C" else -quote.delta
        if not leg.delta["min"] <= magnitude <= leg.delta["max"]:
            return None
        return round(abs(magnitude - leg.delta["target"]), 14)
    if leg.atm:
        return abs(quote.strike - reference)
    if leg.strike is not None and not _equal(quote.strike, leg.strike):
        return None
    return 0.0


def _compatible(leg, quote, chosen):
    if leg.spec.anchor is not None:
        target = chosen[leg.spec.anchor - 1].strike + leg.spec.offset
        if not _equal(quote.strike, target):
            return False
    for relation, prior in zip(leg.relations, chosen):
        if relation == 0:
            if not _equal(quote.strike, prior.strike):
                return False
            if quote.optiontype == prior.optiontype and quote.contract != prior.contract:
                return False
        elif _equal(quote.strike, prior.strike) or (quote.strike - prior.strike) * relation <= 0:
            return False
    return True


def solve_slice(specs: tuple[CompiledLeg, ...], group: pd.DataFrame, spot: float | None):
    """Find a complete package or return a diagnostic, never an incomplete fill."""
    reference, fallback = None, None
    if any(leg.spec.atm for leg in specs):
        reference, fallback = _atm_reference(group, spot)
        if reference is None:
            return None, fallback

    quotes = list(group.loc[group.eligible].itertuples(index=False))
    candidates = []
    for i, leg in enumerate(specs, 1):
        choices = []
        for q in quotes:
            distance = _distance(leg.spec, q, reference)
            if distance is not None:
                choices.append((distance, q))
        if not choices:
            return None, f"no_eligible_quote_leg_{i}"
        choices.sort(key=lambda item: (item[0], item[1].spread, item[1].contract))
        candidates.append(choices)

    # Backtrack over feasible prefixes. A locally best anchor can leave a
    # missing wing. Rank complete packages by the vector of target distances,
    # total spread and then ticker tuple, without building a Cartesian frame.
    best_key = None
    best = None

    def search(chosen, distances):
        nonlocal best, best_key
        i = len(chosen)
        if i == len(specs):
            key = (distances, sum(q.spread for q in chosen), tuple(q.contract for q in chosen))
            if best_key is None or key < best_key:
                best_key, best = key, chosen
            return
        for distance, quote in candidates[i]:
            prefix = (*distances, distance)
            if best_key is not None and prefix > best_key[0][: i + 1]:
                break
            if _compatible(specs[i], quote, chosen):
                search((*chosen, quote), prefix)

    search((), ())
    if best is None:
        return None, "no_joint_strike_solution"
    selected = []
    for i, (leg, q) in enumerate(zip(specs, best)):
        spec = leg.spec
        reason = fallback if spec.atm else None
        target = reference if spec.atm else spec.strike
        if spec.anchor is not None:
            target = best[spec.anchor - 1].strike + spec.offset
        elif q.contract != candidates[i][0][1].contract:
            reason = "joint_constraints" if reason is None else f"{reason},joint_constraints"
        selected.append(
            {
                "contract": q.contract,
                "strike": q.strike,
                "delta": q.delta,
                "bid_price": q.bid_price,
                "ask_price": q.ask_price,
                "entry_mark": q.mark_price,
                "spread": q.spread,
                "leg_id": f"leg{i + 1}",
                "ratio": float(spec.ratio),
                "target_delta": spec.delta["target"] if spec.delta is not None else None,
                "right": spec.right,
                "target_strike": target,
                "quote_time": q.exchange_time,
                "fallback_reason": reason,
            }
        )
    return selected, None
