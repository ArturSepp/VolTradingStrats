"""Funding conventions for inverse perpetual hedges. Rates are decimals."""

from enum import Enum

import numpy as np
import pandas as pd


class Funding(Enum):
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
