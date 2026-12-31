"""Deterministic, in-memory OCA panels for option selection and accounting."""

from numbers import Real

import numpy as np
import pandas as pd
from option_chain_analytics import OptionsDataDFs, generate_simulated_options_data
from scipy.special import ndtr


def call_panel() -> OptionsDataDFs:
    """Generate an index option chain and its spot series for the USD account.

    Returns:
        A deterministic OCA panel at 23:00 UTC on weekdays from 2 January
        to 29 March 2024. Premiums are in USD per underlying unit and each
        contract represents 100 units.
    """
    times = pd.bdate_range("2024-01-02", "2024-03-29", tz="UTC") + pd.Timedelta(hours=23)
    return generate_simulated_options_data(
        ticker="DEMO",
        value_times=times,
        expiries=pd.date_range("2024-02-16 23:00", periods=5, freq="2W-FRI", tz="UTC"),
        spot_prices=100 + 2 * np.sin(np.arange(len(times)) / 7),
        strike_multipliers=np.arange(96, 113, 2) / 100,
    )


def inverse_quote(forward, strike, sign, std):
    """Compute an undiscounted inverse option premium and signed forward delta.

    Args:
        forward: Dated forward in USD per coin.
        strike: Exercise price in the same units as the forward.
        sign: +1 for a call or -1 for a put.
        std: Annualised decimal volatility times the square root of years
            to expiry. The hourly panels use 8,760 hours per year.

    Returns:
        The premium divided by the forward (coin per underlying unit) and
        the dimensionless delta of the unnormalised premium with respect to
        the forward. The inputs fix both values without a separate clock
        or random draw.
    """
    d1 = np.log(forward / strike) / std + std / 2
    delta = sign * ndtr(sign * d1)
    return np.maximum(delta - sign * strike / forward * ndtr(sign * (d1 - std)), 0), delta


def inverse_panel() -> tuple[OptionsDataDFs, pd.DataFrame]:
    """Generate 60 weekly inverse call and put pairs with predetermined orders.

    Returns:
        A deterministic OCA panel and a table of entries, expiries and tickers.
        The hourly UTC clock starts on 5 January 2024 at 08:00. At each Friday
        entry the rounded index sets the strike for both legs. Premiums are
        in coin per underlying unit, prices of the index, dated forward and
        perpetual are in USD per coin, and funding is a signed decimal per
        hour. The final index observation supplies the last settlement.
    """
    clock = pd.date_range("2024-01-05 08:00", periods=60 * 168 + 1, freq="h", tz="UTC")
    t = np.arange(len(clock))
    spot = 100 * np.exp(0.04 * np.sin(t / 56) + 0.001 * t / 24)
    prices = pd.DataFrame(
        {
            "index_price": spot,
            "mark_price": spot * 1.0001,
            "last_price": spot,
            "fund": 0.00001 * np.cos(t / 72),
            "funding_proxy": False,
        },
        index=clock,
    )
    decisions = []
    rows = []
    for start in range(0, len(t) - 1, 168):
        end = start + 168
        times = clock[start:end]
        order = {"entry": times[0], "expiry": clock[end]}
        strike = round(spot[start])
        f = spot[start:end] * 1.001
        for cp, sign in [("C", 1), ("P", -1)]:
            symbol = f"SIM-{end}-{strike}-{cp}"
            order["ATM " + cp] = symbol
            mark, delta = inverse_quote(
                f, strike, sign, 0.55 * np.sqrt(np.arange(168, 0, -1) / 8760)
            )
            rows.append(
                pd.DataFrame(
                    {
                        "exchange_time": times,
                        "expiry": clock[end],
                        "strike": strike,
                        "contract": symbol,
                        "optiontype": cp,
                        "source_time": times,
                        "underlying_price": f,
                        "mark_price": mark,
                        "delta": delta,
                        "estimated": False,
                        "bid_price": mark * 0.96,
                        "ask_price": mark * 1.02,
                    }
                )
            )
        decisions.append(order)
    data = OptionsDataDFs(
        chain_ts=pd.concat(rows, ignore_index=True), spot_data=prices, ticker="SIM"
    )
    return data, pd.DataFrame(decisions)


def inverse_random_panel(
    weeks: int = 60,
    implied_vol: float = 0.55,
    realised_vol: float | None = None,
    seed: int = 0,
) -> OptionsDataDFs:
    """Simulate a weekly inverse option market on an hourly UTC clock.

    Starting at 100, a single ordered PCG64 draw supplies standard normals Z.
    Each hourly log return is -sigma² / (2 * 8760) + sigma * Z / sqrt(8760),
    so the expected simple price return is zero. Each Friday at 08:00 UTC
    the current index fixes five strikes through the next Friday.

    Args:
        weeks: Positive number of complete 168-hour listings.
        implied_vol: Positive annualised decimal volatility for option marks.
        realised_vol: Positive annualised diffusion volatility sigma. Defaults
            to implied_vol. The realised sample statistic varies by path.
        seed: Nonnegative integer for the local NumPy PCG64 generator.

    Returns:
        OCA quotes in coin per underlying unit and a perpetual panel with
        decimal hourly funding. The last index observation settles the final
        expiry. The market contains no trading instructions.

    Raises:
        ValueError: Invalid horizon, volatility, seed or simulated prices.
    """
    if type(weeks) is not int or weeks <= 0:
        raise ValueError(f"weeks must be a positive integer, got {weeks!r}")
    if type(seed) is not int or seed < 0:
        raise ValueError(f"seed must be a nonnegative integer, got {seed!r}")
    if realised_vol is None:
        realised_vol = implied_vol
    for name, value in (("implied_vol", implied_vol), ("realised_vol", realised_vol)):
        if (
            isinstance(value, bool)
            or not isinstance(value, Real)
            or not np.isfinite(value)
            or value <= 0
        ):
            raise ValueError(f"{name} must be finite and positive, got {value!r}")

    hours = 168 * weeks
    clock = pd.date_range(
        "2024-01-05 08:00",
        periods=hours + 1,
        freq="h",
        tz="UTC",
    )
    rng = np.random.Generator(np.random.PCG64(seed))
    sigma = float(realised_vol)
    shocks = rng.standard_normal(hours)
    increments = -sigma * sigma / (2 * 8760) + sigma * shocks / np.sqrt(8760)
    spot = 100.0 * np.exp(np.r_[0.0, np.cumsum(increments)])
    if not (np.isfinite(spot) & (spot > 0)).all():
        raise ValueError(f"Invalid index path for realised_vol={sigma!r}, seed={seed}")
    market = pd.DataFrame(
        {
            "index_price": spot,
            "mark_price": spot * 1.0001,
            "last_price": spot,
            "fund": 0.00001 * np.cos(np.arange(hours + 1) / 72),
            "funding_proxy": False,
        },
        index=clock,
    )
    std = implied_vol * np.sqrt(np.arange(168, 0, -1) / 8760)
    rows = []
    for start in range(0, hours, 168):
        end = start + 168
        times = clock[start:end]
        forward = spot[start:end] * 1.001
        for level in (0.95, 0.975, 1.0, 1.025, 1.05):
            strike = spot[start] * level
            for right, sign in (("C", 1), ("P", -1)):
                contract = f"SIM-{clock[end]:%Y%m%d}-{strike:.8g}-{right}"
                mark, delta = inverse_quote(forward, strike, sign, std)
                rows.append(
                    pd.DataFrame(
                        {
                            "exchange_time": times,
                            "expiry": clock[end],
                            "strike": strike,
                            "contract": contract,
                            "optiontype": right,
                            "source_time": times,
                            "underlying_price": forward,
                            "mark_price": mark,
                            "delta": delta,
                            "estimated": False,
                            "bid_price": mark * 0.96,
                            "ask_price": mark * 1.02,
                        }
                    )
                )
    return OptionsDataDFs(
        chain_ts=pd.concat(rows, ignore_index=True),
        spot_data=market,
        ticker="SIM",
    )
