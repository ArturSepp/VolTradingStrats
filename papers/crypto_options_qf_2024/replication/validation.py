"""Licensed market adapters and validation at the boundary of the QF study."""

import json
from pathlib import Path

import numpy as np
import pandas as pd


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Repeated key in market.json")
    return result


def read_manifest(manifest, *, panels=False):
    """Validate the portable contract without reading any of the datasets."""
    doc = json.loads(manifest.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    schema = json.loads(Path(__file__).with_name("market.json").read_text(encoding="utf8"))
    if (
        not isinstance(doc, dict)
        or type(doc.get("version")) is not int
        or doc["version"] != schema["version"]
        or doc.get("conventions") != schema["conventions"]
        or type(doc["conventions"]["multiplier"]) is not int
    ):
        raise ValueError("Expected market.json version 1 conventions for this QF replay")
    if set(doc) - set(schema) - {"synthetic"} or type(doc.get("synthetic", False)) is not bool:
        raise ValueError("Unexpected manifest key or synthetic flag in market.json")
    if (panels or "panel_conventions" in doc) and (
        doc.get("panel_conventions") != schema["panel_conventions"]
    ):
        raise ValueError("Expected panel_conventions from the market.json template")
    locations = doc.get("roots")
    if not isinstance(locations, dict) or set(locations) - set(schema["roots"]):
        raise ValueError("Expected known input directories in market.json roots")
    for value in locations.values():
        if (
            not isinstance(value, str)
            or not value.strip()
            or "://" in value
            or value.replace("\\", "/").startswith("//")
            or "\x00" in value
        ):
            raise ValueError("Expected local directories in market.json roots")
    return doc


def paths(action, out, manifest=None):
    """Resolve only the files needed for this operation. Never discover personal paths."""
    if manifest is not None:
        locations = read_manifest(manifest, panels=action == "panels")["roots"]
        roots = {key: manifest.parent / val for key, val in locations.items()}
    else:
        roots = {}
    roots["projection"] = out / "market"
    needed = []
    if action == "panels":
        needed.append(("panels", ""))
    if action in ("tables", "archive", "all"):
        needed += [("marks", "archive_check.csv"), ("archive", "")]
    if action in ("archive", "all"):
        needed += [
            ("archive", "BTC_rolls.feather"),
            ("archive", "BTC_marks.feather"),
            ("raw", "BTC_perp_freq_H.feather"),
            ("marks", "BTC_inputs.csv.gz"),
        ]
    for coin in ("BTC", "ETH"):
        if action in ("prepare", "marks", "weeks", "all"):
            needed.append(("marks", f"{coin}_inputs.csv.gz"))
        if action == "prepare":
            needed.append(("raw", f"{coin}_freq_H.feather"))
        if action in ("marks", "weeks", "all"):
            needed += [("projection", f"{coin}_{key}.parquet") for key in ("quotes", "decisions")]
        if action in ("oos", "all"):
            needed += [
                ("oos", f)
                for f in (f"{coin}_meta.csv", f"{coin}_raw.parquet", f"price_{coin}.parquet")
            ]
    absent = [
        f"{k}/{name}"
        for k, name in needed
        if k not in roots or not ((roots[k] / name).is_file() if name else roots[k].is_dir())
    ]
    if absent:
        raise ValueError(
            "Missing licensed inputs "
            + ", ".join(absent)
            + ". Supply --inputs market.json. Run --prepare for projections. "
            "Use --fixture or --reference offline."
        )
    return roots


def utc(times, label):
    if str(getattr(times.dtype, "tz", None)) != "UTC" or times.isna().any():
        raise ValueError(f"Expected complete UTC timestamps for {label}")


def prices(frame, clock):
    utc(frame.index, "market")
    if not frame.index.as_unit("ns").equals(clock.as_unit("ns")):
        raise ValueError("Incomplete or unordered hourly market")
    px = frame[["index_price", "last_price", "mark_price"]]
    if not np.isfinite(px).all().all() or px.le(0).any().any():
        raise ValueError("Expected positive index, perpetual execution and mark")
    if not np.isfinite(frame.fund).all() or frame.fund.abs().ge(1).any():
        raise ValueError("Expected signed decimal hourly funding")
    for col in ("funding_proxy", "perp_observed"):
        if not pd.api.types.is_bool_dtype(frame[col]) or frame[col].isna().any():
            raise ValueError(f"Missing boolean proxy flag {col}")
    if (
        frame.source.isna().any()
        or not frame.funding_proxy.eq(frame.source.ne("Deribit interest_1h")).all()
    ):
        raise ValueError("Inconsistent funding source and proxy flag")
    if "perp_obs" in frame:
        if (
            not frame.perp_observed.eq(frame.perp_obs.notna()).all()
            or not frame.perp_observed.eq(np.arange(len(clock)) % 168 == 0).all()
            or not frame.mark_price.eq(frame.perp_obs.fillna(frame.perp)).all()
            or not frame.last_price.eq(frame.perp).all()
            or not frame.fund.eq(frame.interest_1h).all()
        ):
            raise ValueError("Inconsistent perpetual boundary, candle or hourly funding")
    elif (
        not frame.spot_source.isin(["perpetual index", "option index", "trade"]).all()
        or not frame.spot_source.eq("perpetual index").eq(frame.perp_observed).all()
    ):
        raise ValueError("Inconsistent index proxy")
    for key in ("source_time", "perp_source_time", "index_source_time", "funding_source_time"):
        if key in frame:
            utc(frame[key], key)
            if frame[key].gt(frame.index).any():
                raise ValueError(f"Future market observation for {key}")


def contracts(coin, quotes):
    """Check symbol, strike, right and exact settlement before constructing a chain."""
    if quotes[["contract", "strike", "expiry", "optiontype"]].isna().any().any():
        raise ValueError("Incomplete option identity")
    contracts = quotes[["contract", "strike", "expiry", "optiontype"]].drop_duplicates()
    # Parse Deribit symbols independently of the host's month-name locale.
    months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    if contracts.contract.duplicated().any():
        raise ValueError("Changed contract identity")
    for symbol, strike, expiry, right in contracts.itertuples(index=False, name=None):
        code = f"{expiry.day}{months[expiry.month - 1]}{expiry.year % 100:02d}"
        if (
            right not in ("P", "C")
            or symbol != f"{coin}-{code}-{strike:g}-{right}"
            or expiry != expiry.normalize() + pd.Timedelta(hours=8)
        ):
            raise ValueError("Contract identity disagrees with option fields")


def options(coin, quotes, orders, slots, *, reconstructed):
    """Check the actual panel used for valuation. Bid and ask are needed only on quoted fills."""
    for col in ("exchange_time", "expiry", "source_time"):
        utc(quotes[col], col)
    for col in ("entry", "expiry"):
        utc(orders[col], col)
    if (
        quotes.duplicated(["exchange_time", "contract"]).any()
        or quotes.exchange_time.ge(quotes.expiry).any()
        or quotes.source_time.gt(quotes.exchange_time).any()
        or not pd.api.types.is_bool_dtype(quotes.estimated)
        or quotes.estimated.isna().any()
        or not quotes.estimated.eq(quotes.source_time.lt(quotes.exchange_time)).all()
    ):
        raise ValueError("Duplicate, expired, future or incorrectly flagged option observation")
    if reconstructed:
        utc(orders.forward_source, "forward_source")
        if not quotes.estimated.all() or orders.forward_source.ge(orders.entry).any():
            raise ValueError("Expected prior trade and forward observations")
    if "multiplier" in quotes and (
        quotes.multiplier.isna().any() or not quotes.multiplier.eq(1).all()
    ):
        raise ValueError("Expected a unit option multiplier")
    numeric = quotes[["strike", "mark_price", "underlying_price", "mark_iv", "delta"]]
    signed = np.where(quotes.optiontype.eq("C"), 1, -1) * quotes.delta
    if (
        not np.isfinite(numeric).all().all()
        or quotes.strike.le(0).any()
        or quotes.mark_price.lt(0).any()
        or quotes.underlying_price.le(0).any()
        or not quotes.mark_iv.between(0, 5).all()
        or not signed.between(0, 1).all()
    ):
        raise ValueError("Invalid option mark, strike, forward, decimal IV or signed delta")
    contracts(coin, quotes)
    keys = orders.melt(id_vars=["entry", "expiry"], value_vars=slots, value_name="contract")
    entry = keys.merge(
        quotes,
        left_on=["entry", "expiry", "contract"],
        right_on=["exchange_time", "expiry", "contract"],
        how="left",
        validate="m:1",
    )
    if entry.source_time.isna().any():
        raise ValueError("Missing entry option")
    if not reconstructed and (
        entry.estimated.any()
        or not np.isfinite(entry[["bid_price", "ask_price"]]).all().all()
        or entry.bid_price.le(0).any()
        or entry.ask_price.lt(entry.bid_price).any()
        or entry.mark_price.le(0).any()
    ):
        raise ValueError("A live two-sided entry quote is required for midpoint charges")
    return entry
