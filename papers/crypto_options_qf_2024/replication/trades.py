"""Reconstruct hourly inverse marks from the archived stream of Deribit prints."""

import numpy as np
import pandas as pd
from scipy.special import ndtr

from .inputs import inverse_quote
from .specs import OOS

HOUR = 3_600_000  # exchange milliseconds


def bisect(low, high, below):
    """Midpoint of a monotone bracket after 31 halvings (reference resolution)."""
    for _ in range(31):
        trial = (low + high) / 2
        mask = below(trial)
        low, high = np.where(mask, trial, low), np.where(mask, high, trial)
    return (low + high) / 2


def infer(trades):
    """Use trade IV to locate the forward, then invert the separately recorded mark."""
    spot, strike, side, trade, mark, iv = (
        trades[["index_price", "K", "cp", "price", "mark_price", "iv"]].to_numpy(float).T
    )
    tau = np.sqrt((trades.t + 168 * HOUR - trades.timestamp).to_numpy() / (8760 * HOUR))
    std = np.maximum(iv * 0.01 * tau, 1e-9)

    def price(f, s):
        d = np.log(f / strike) / s + s / 2
        return side * (ndtr(side * d) - strike / f * ndtr(side * (d - s)))

    forward = bisect(0.94 * spot, 1.06 * spot, lambda f: side * (price(f, std) - trade) < 0)
    implied = bisect(1.0e-8, 1.0, lambda s: price(forward, s) < mark) / tau
    basis = forward / spot - 1
    prob = ndtr(side * (np.log(forward / strike) / std - std / 2))
    use = (
        (abs(basis) < 0.03)
        & (prob > 0.003)
        & (trade > 0)
        & (mark > 0)
        & (implied >= 0.015)
        & (implied <= 5)
        & (iv >= 1)
        & (iv <= 500)
    )
    return trades.assign(mark_iv=implied, basis=basis).loc[use]


def load_trades(coin, cache):
    # Whitelist only pair identifiers and the pre-roll futures quote from the candidate cache.
    candidates = pd.read_csv(
        cache / f"{coin}_meta.csv",
        usecols=["t", "K", "fw", "forward_age_s", "C", "P"],
        converters={"fw": float, "forward_age_s": float},
    )
    # Candidate rows are referenced by original zero-based row number. Never re-sort here.
    if (
        candidates.duplicated(["t", "K"]).any()
        or not np.isfinite(candidates[["t", "K", "fw", "forward_age_s"]]).all().all()
        or candidates[["K", "fw", "forward_age_s"]].le(0).any().any()
    ):
        raise ValueError("Expected unique candidate pairs with prior dated forwards")
    trades = pd.read_parquet(cache / f"{coin}_raw.parquet")
    if (
        not pd.api.types.is_integer_dtype(trades.pair)
        or trades.pair.isna().any()
        or not trades.pair.between(0, len(candidates) - 1).all()
        or not trades.cp.isin([-1, 1]).all()
        or not np.isfinite(trades[["timestamp", "trade_seq", "amount"]]).all().all()
        or trades.amount.le(0).any()
    ):
        raise ValueError("Invalid trade ID, time, side or amount")
    if not np.array_equal(
        candidates[["t", "K"]].to_numpy()[trades.pair], trades[["t", "K"]].to_numpy()
    ):
        raise ValueError("Candidate and trade IDs differ")
    before = trades[trades.timestamp < trades.t]
    volume = (
        before[before.timestamp >= before.t - 24 * HOUR]
        .groupby(["pair", "cp"])
        .amount.sum()
        .unstack()
        .fillna(0)
    )
    candidates["prior_volume"] = volume.sum(axis=1).reindex(candidates.index, fill_value=0)
    candidates["distance"] = (candidates.K - candidates.fw).abs()
    choices = candidates.sort_values(
        ["t", "prior_volume", "distance"], ascending=[True, False, True]
    ).drop_duplicates("t")
    if not before.groupby("pair").cp.nunique().reindex(choices.index).eq(2).all():
        raise ValueError("Need prior prints on both sides")
    if not (choices.forward_age_s > 0).all():
        raise ValueError("Forward must precede entry")
    entries = choices.rename(
        columns={"C": "ATM C", "P": "ATM P", "K": "strike", "fw": "roll_forward"}
    ).copy()
    entries["entry"] = pd.to_datetime(entries.t, unit="ms", utc=True)
    entries["expiry"] = entries.entry + pd.Timedelta(days=7)
    entries["forward_source"] = entries.entry - pd.to_timedelta(entries.forward_age_s, unit="s")
    if not pd.DatetimeIndex(entries.entry).as_unit("ns").equals(OOS.clock[:-1:168]):
        raise ValueError("Missing weekly decision")
    selected = trades[trades.pair.isin(entries.index)]
    return entries, infer(selected).sort_values(["timestamp", "trade_seq"])


def reconstruct(coin, cache):
    px = pd.read_parquet(
        cache / f"price_{coin}.parquet",
        columns=["index_price", "perp_obs", "perp", "interest_1h", "delivery"],
    )
    px.index = pd.to_datetime(px.index, unit="ms", utc=True).as_unit("ns")
    if not px.index.equals(OOS.clock):
        raise ValueError("Incomplete perpetual or funding calendar")
    px = px.assign(
        mark_price=px.perp_obs.fillna(px.perp),
        last_price=px.perp,
        perp_observed=px.perp_obs.notna(),
        fund=px.interest_1h,
        funding_proxy=False,
        source="Deribit interest_1h",
    )
    orders, tape = load_trades(coin, cache)
    hours = px.index[:-1]
    ms = hours.as_unit("ms").asi8
    ticks = pd.DataFrame({"time": ms, "pair": orders.index.repeat(168)})
    prior = pd.merge_asof(
        ticks, tape, by="pair", left_on="time", right_on="timestamp", allow_exact_matches=False
    )
    if prior.timestamp.isna().any() or not (prior.timestamp < prior.time).all():
        raise ValueError("No prior valid observation")
    remaining = prior.t + 168 * HOUR - ms
    decay = remaining / (prior.t + 168 * HOUR - prior.timestamp)
    f = px.index_price.to_numpy()[:-1] * (1 + prior.basis * decay)
    f.iloc[::168] = orders.roll_forward.to_numpy()
    sigma = prior.mark_iv * np.sqrt(remaining / (8760 * HOUR))
    rows = []
    for cp, sign in [("C", 1), ("P", -1)]:
        mark, delta = inverse_quote(f, prior.K, sign, sigma)
        rows.append(
            pd.DataFrame(
                {
                    "exchange_time": hours,
                    "expiry": orders.expiry.array.repeat(168),
                    "contract": orders["ATM " + cp].array.repeat(168),
                    "strike": prior.K,
                    "optiontype": cp,
                    "mark_price": mark,
                    "delta": delta,
                    "mark_iv": prior.mark_iv,
                    "underlying_price": f,
                    "bid_price": np.nan,
                    "ask_price": np.nan,
                    "estimated": True,
                    "source_time": pd.to_datetime(prior.timestamp, unit="ms", utc=True),
                    "age_hr": (ms - prior.timestamp) / HOUR,
                    "source_side": prior.cp,
                    "trade_seq": prior.trade_seq,
                }
            )
        )
    return orders, pd.concat(rows, ignore_index=True), px
