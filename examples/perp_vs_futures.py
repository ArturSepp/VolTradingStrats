"""Lesson 12. Compare a long perpetual hedge with dated futures for an options book.

calculate() uses simulated USD closes and decimal hourly funding. Pass SavedHistory
to read matching local OCA responses. The comparison measures rates.
"""

from enum import Enum
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pandas as pd
from option_chain_analytics.deribit_history import HistoryError, HistoryRequest, load_deribit_responses

from vol_trading_strats.synthetic import inverse_panel


HOUR = pd.Timedelta(hours=1)
HOURS_PER_YEAR = 365 * 24


class SavedHistory(NamedTuple):
    """Explicit symbols and UTC hour ends in [start, end) for a local OCA archive."""

    perpetual: str
    expiries: dict[str, pd.Timestamp]
    start: pd.Timestamp
    end: pd.Timestamp
    raw_path: Path


class Study(NamedTuple):
    """Unrounded hourly funding, all live tenors and completed daily snapshots."""

    hourly: pd.DataFrame
    basis: pd.DataFrame
    daily: pd.DataFrame
    source: str


def _hour(t, label):
    if not isinstance(t, pd.Timestamp) or str(t.tz) != "UTC" or t != t.floor("h"):
        raise ValueError(f"{label} requires an exact UTC hour, got {t}")


def _clock(perpetual, expiries, start, end):
    _hour(start, "start")
    _hour(end, "end")
    if end - start < 168 * HOUR or (end - start) % (24 * HOUR):
        raise ValueError(f"Need seven or more complete 24-hour days in [{start}, {end})")
    if perpetual not in ("BTC-PERPETUAL", "ETH-PERPETUAL"):
        raise ValueError("Specify BTC-PERPETUAL or ETH-PERPETUAL")
    if not isinstance(expiries, dict) or len(expiries) < 2:
        raise ValueError("Supply at least two dated futures and their UTC expiries")
    months = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
    for symbol, expiry in expiries.items():
        _hour(expiry, f"expiry of {symbol}")
        date = f"{expiry.day}{months[expiry.month - 1]}{expiry.year % 100:02d}"
        if symbol != f"{perpetual[:3]}-{date}":
            raise ValueError(f"Instrument {symbol} disagrees with {perpetual} or expiry {expiry}")
        if expiry <= start:
            raise ValueError(f"{symbol} already expired at {start}")
    if max(expiries.values()) <= end - HOUR:
        raise ValueError(f"No live future for {perpetual} at {max(expiries.values())}")
    return pd.date_range(start, end, freq=HOUR, inclusive="left", name="timestamp")


def _synthetic():
    """Use a week of the VTS market clock and a separate simulated futures curve."""
    data, _ = inverse_panel()
    start = pd.Timestamp("2024-01-08 01:00", tz="UTC")
    # Annual simple spreads are simulation inputs. No option forward enters the comparison.
    curve = {
        "BTC-12JAN24": ("2024-01-12 08:00", .06),
        "BTC-26JAN24": ("2024-01-26 08:00", -.03),
        "BTC-29MAR24": ("2024-03-29 08:00", .04),
    }
    expiries = {k: pd.Timestamp(date, tz="UTC") for k, (date, _) in curve.items()}
    perpetual = "BTC-PERPETUAL"
    clock = _clock(perpetual, expiries, start, start + 168 * HOUR)
    market = data.spot_data.loc[clock]
    prices = market.last_price.rename(perpetual)
    funding = market.fund.rename("interest_1h")
    futures = pd.DataFrame(index=clock)
    for symbol, expiry in expiries.items():
        hours = (expiry - clock) / HOUR
        futures[symbol] = prices.where(hours > 0) * (1 + curve[symbol][1] * hours / HOURS_PER_YEAR)
    return prices, funding, futures, expiries


def _check(series, expected, label, *, price):
    if not series.index.equals(expected):
        duplicate = series.index[series.index.duplicated()]
        different = series.index.symmetric_difference(expected)
        problems = duplicate.union(different)
        bad = problems.min() if len(problems) else expected[0]
        raise ValueError(f"{label} missing, duplicate or shifted hour at {bad}")
    values = series.to_numpy(dtype=float)
    invalid = ~np.isfinite(values)
    if price:
        invalid |= values <= 0
    if invalid.any():
        raise ValueError(f"{label} invalid {series.name} at {expected[invalid][0]}")


def _read(kind, symbol, clock, folder):
    """Request candle opens one hour earlier. Align all results by completed hour."""
    funding = kind == "funding"
    shift = pd.Timedelta(0) if funding else HOUR
    start, end = clock[0], clock[-1] + HOUR
    label = f"{kind} {symbol} ends [{start}, {end})"
    rows = []
    for request in HistoryRequest.hourly_windows(kind, symbol, start - shift, end - shift):
        try:
            rows.extend(load_deribit_responses(request, folder))
        except (HistoryError, OSError) as exc:
            raise ValueError(f"{label}, request [{request.start}, {request.end}) failed with {exc}") from exc
    time, field = ("timestamp", "interest_1h") if funding else ("close_time", "close")
    frame = pd.DataFrame(rows)
    if time not in frame or field not in frame:
        raise ValueError(f"{label} requires {time} and {field}")
    times = pd.to_datetime(frame[time], unit="ms", utc=True).dt.as_unit("ns")
    series = pd.Series(frame[field].to_numpy(), index=pd.DatetimeIndex(times), name=field)
    _check(series, clock.as_unit("ns"), label, price=not funding)
    return series.rename(field if funding else symbol)


def _saved(history):
    if not isinstance(history, SavedHistory):
        raise ValueError("Supply SavedHistory with exact UTC bounds and a local response directory")
    perpetual, expiries, start, end, folder = history
    if not isinstance(folder, Path):
        raise ValueError("Supply the saved OCA directory as a Path")
    clock = _clock(perpetual, expiries, start, end).as_unit("ns")
    prices = _read("candles", perpetual, clock, folder)
    funding = _read("funding", perpetual, clock, folder)
    futures = pd.DataFrame(index=clock)
    for symbol, expiry in expiries.items():
        futures[symbol] = _read("future_candles", symbol, clock[clock < expiry], folder)
    return prices, funding, futures, expiries


# OCA get_funding_rate aggregates eight-hour quotes. Here each interest_1h is already final.
def _compare(prices, funding, futures, expiries, source):
    clock = futures.index
    if funding.name != "interest_1h":
        raise ValueError("Use completed interest_1h funding only")
    if not futures.columns.is_unique or set(futures) != set(expiries):
        raise ValueError("Futures columns must match the specified expiries exactly")
    _check(prices, clock, f"candles {prices.name}", price=True)
    _check(funding, clock, f"funding {prices.name}", price=False)
    hourly = pd.DataFrame(dict(perpetual=prices.name, perp_close=prices, interest_1h=funding))
    hourly.index.name = "timestamp"
    # The first 23 hours do not yet have a full day. No future rates enter the sum.
    day = funding.rolling(24, min_periods=24).sum()
    hourly["funding_ann"] = day * 365
    hourly["long_24h"] = -day
    hourly["long_ann"] = -hourly.funding_ann

    slices = []
    for symbol in futures:
        expiry = expiries[symbol]
        live = clock[clock < expiry]
        expired = futures.loc[clock >= expiry, symbol].dropna()
        if not expired.empty:
            raise ValueError(f"Expired future {symbol} used at {expired.index[0]}")
        close = futures.loc[live, symbol]
        _check(close, live, f"future_candles {symbol}", price=True)
        hours = (expiry - live) / HOUR
        perp = prices.loc[live]
        slices.append(pd.DataFrame(dict(
            timestamp=live, symbol=symbol, expiry=expiry, hours=hours,
            future_close=close, perp_close=perp,
            basis_ann=(close / perp - 1) * HOURS_PER_YEAR / hours,
        )).reset_index(drop=True))
    basis = pd.concat(slices, ignore_index=True).sort_values(
        ["timestamp", "expiry", "symbol"], ignore_index=True,
    )
    basis["rank"] = basis.groupby("timestamp").cumcount() + 1
    front = basis.loc[basis["rank"] == 1].set_index("timestamp")
    daily = hourly.iloc[23::24].join(front[["symbol", "hours", "basis_ann"]])
    daily["long_7d"] = daily.long_24h.rolling(7, min_periods=7).sum()
    daily["funding_7d_ann"] = -daily.long_7d * 365 / 7
    return Study(hourly, basis, daily, source)


def calculate(history: SavedHistory | None = None) -> Study:
    """Compare past funding with current simple basis for a one-coin long hedge."""
    if history is None:
        return _compare(*_synthetic(), source="Synthetic BTC | separate dated closes | no random draws")
    return _compare(*_saved(history), source="Saved OCA responses | supplied maturities only")


class Locals(Enum):
    PERP_VS_FUTURES = 1


def run_local(local: Locals):
    if local is not Locals.PERP_VS_FUTURES:
        raise ValueError(f"Unknown local case: {local}")
    study = calculate()
    print(study.source)
    print("Options book with negative delta | one-coin long hedge | UTC hour ends | USD per coin")
    print("Positive funding costs the long. The basis quote alone cannot measure realised futures P&L.")
    print("Completed 24-hour funding and nearest live future | annual rates in decimals")
    columns = ["funding_ann", "long_ann", "symbol", "hours", "basis_ann"]
    print(study.daily[columns].to_string(float_format="{:.6f}".format))
    print(f"Seven-day funding flow on one long BTC = {study.daily.long_7d.iloc[-1]:+.8f} BTC")
    print("All live contracts at the last observation")
    print(study.basis.loc[study.basis.timestamp == study.daily.index[-1]].to_string(index=False))


if __name__ == "__main__":
    run_local(local=Locals.PERP_VS_FUTURES)
