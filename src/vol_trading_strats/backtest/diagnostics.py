"""Library timings are opt-in via the vol_trading_strats.backtest debug logger."""

import logging
from functools import wraps
from time import perf_counter


def timer(function):
    logger = logging.getLogger(function.__module__)

    @wraps(function)
    def measured(*args, **kwargs):
        if not logger.isEnabledFor(logging.DEBUG):
            return function(*args, **kwargs)
        start = perf_counter()
        try:
            return function(*args, **kwargs)
        finally:
            logger.debug("%s took %.3fs", function.__name__, perf_counter() - start)

    return measured
