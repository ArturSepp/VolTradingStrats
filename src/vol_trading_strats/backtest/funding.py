"""Funding conventions for inverse perpetual hedges. Rates are decimals."""

from enum import Enum

import numpy as np
import pandas as pd


class Funding(Enum):
    """Specify which hedge exposure pays a decimal funding rate.

    Attributes:
        LEGACY: Label for OCA eight-hour funding at block start on the prior dynamic crypto
            hedge, with no grouped accrual in missing option sessions. Omit hourly rates in
            account replay to use this convention. Inverse replay rejects this member.
        PRIOR: Apply the ending hour’s rate to the hedge carried into that hour. A positive
            rate debits a long hedge.
        TARGET: Apply the ending hour’s rate to the end target of the accruing roll. At expiry
            that target is zero even when a new roll opens.
    """
    # The historical provider groups 8h quotes at block start and omits missing sessions.
    LEGACY = "oca_8h_block_start_prior"
    PRIOR = "realized_1h_end_prior"
    TARGET = "realized_1h_end_target_flat_at_expiry"


def hourly_rates(series: pd.Series, clock: pd.DatetimeIndex) -> np.ndarray:
    """Validate one already accrued rate per hour, including a seed at t0."""
    if (
        not series.index.as_unit("ns").equals(clock.as_unit("ns"))
        or clock.tz is None
        or not (clock.diff()[1:] == pd.Timedelta(hours=1)).all()
    ):
        raise ValueError("Funding must cover the exact timezone-aware hourly account clock")
    rates = series.to_numpy(dtype=float)
    if not np.isfinite(rates).all():
        raise ValueError("Missing hourly funding")
    return rates


def funding_pnl(rate, prior, target=None, exposure: Funding = Funding.PRIOR):
    """Payment for the interval ending now. Positive funding debits long hedges."""
    if exposure == Funding.TARGET and target is not None:
        return -target * rate
    if exposure == Funding.PRIOR:
        return -prior * rate
    raise ValueError("Specify realized hourly exposure and its position")
