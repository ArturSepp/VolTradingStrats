"""Local observed inputs only. Do not read account outcomes during selection."""

from itertools import pairwise
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
from option_chain_analytics import OptionsDataDFs
from pyarrow import ipc

from vol_trading_strats.backtest.selection import liquid_bracket
from vol_trading_strats.synthetic import inverse_quote

from . import validation
from .specs import MARKS, SLOTS


def periods(tenor):
    dates = pd.date_range("2019-04-05 08:00", "2024-10-01", freq="W-FRI", tz="UTC")
    if tenor != "W":
        dates = dates[(dates + pd.Timedelta(weeks=1)).month != dates.month]
    if tenor == "Q":
        dates = dates[dates.month % 3 == 0]
    last = MARKS.clock[-1]
    return [(a, b) for a, b in pairwise(dates) if a < last]


def scan(path, symbols=None):
    """Bound memory by projecting Friday decisions first, then retained contracts."""
    cols = [
        "exchange_time",
        "contract",
        "expiry",
        "optiontype",
        "strike",
        "underlying_price",
        "delta",
        "mark_price",
        "mark_iv",
        "bid_price",
        "ask_price",
        "open_interest",
    ]
    frames = []
    hour = pd.Timedelta(hours=1).value
    with ipc.open_file(str(path)) as file:
        missing = set(cols).difference(file.schema.names)
        if missing:
            raise ValueError(f"Missing chain fields {sorted(missing)}")
        for extra in ("multiplier", "source_time"):
            if extra in file.schema.names:
                cols.append(extra)
        for field in ("exchange_time", "expiry"):
            if file.schema.field(field).type != pa.timestamp("ns", tz="UTC"):
                raise ValueError(f"Expected UTC nanoseconds in {field}")
        for i in range(file.num_record_batches):
            rows = file.get_batch(i).select(cols)
            if symbols is None:
                t = rows.column("exchange_time").cast("int64").to_numpy()
                ex = rows.column("expiry").cast("int64").to_numpy()
                # Unix epoch starts on Thursday. Friday 08:00 is hour 32.
                keep = (t % (168 * hour) == 32 * hour) & (ex > t) & (ex - t <= 98 * 24 * hour)
            else:
                keep = pc.is_in(rows.column("contract"), value_set=symbols)
            if pc.any(keep).as_py():
                frames.append(rows.filter(keep).to_pandas())
    if not frames:
        raise ValueError(f"No matching observations in {path.name}")
    quotes = pd.concat(frames, ignore_index=True)
    if quotes.duplicated(["exchange_time", "contract"]).any():
        raise ValueError("Duplicate contract and UTC quote hour")
    if not quotes.exchange_time.eq(quotes.exchange_time.dt.floor("h")).all():
        raise ValueError("Expected on-hour UTC option observations")
    if "source_time" in quotes:
        validation.utc(quotes.source_time, "option source_time")
        if not quotes.source_time.eq(quotes.exchange_time).all():
            raise ValueError("Raw quotes must be contemporaneous. Leave missing quotes absent.")
    if "multiplier" in quotes and not quotes.multiplier.eq(1).fillna(False).all():
        raise ValueError("Expected a unit option multiplier")
    if not np.isfinite(quotes.open_interest).all() or quotes.open_interest.lt(0).any():
        raise ValueError("Expected finite non-negative open interest")
    return quotes


def market(coin, root):
    data = pd.read_csv(root / f"{coin}_inputs.csv.gz", index_col=0, parse_dates=True)
    validation.utc(data.index, "aligned market")
    data.index = data.index.as_unit("ns")
    for col in ("source_time", "index_source_time", "perp_source_time", "funding_source_time"):
        if col in data:
            data[col] = pd.to_datetime(data[col])
    if "funding_proxy" not in data:
        data["funding_proxy"] = data["source"].ne("Deribit interest_1h")
    validation.prices(data, MARKS.clock)
    return data


def prepare(coin: str, raw: Path, inputs: Path, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    path = raw / f"{coin}_freq_H.feather"
    prices = market(coin, inputs)
    chain = scan(path)
    validation.contracts(coin, chain)
    events = OptionsDataDFs(chain_ts=chain, spot_data=prices, ticker=coin)
    decisions = []
    for tenor in "WMQ":
        for a, b in periods(tenor):
            chain = events.get_time_slice(timestamp=a)
            legs = {} if chain.empty else liquid_bracket(chain[chain.expiry == b], (10, 25, 50))
            decisions.append(dict(tenor=tenor, entry=a, expiry=b, **legs))
    orders = pd.DataFrame(decisions)
    if not set(SLOTS).issubset(orders) or orders[SLOTS].dropna().empty:
        raise ValueError(f"No complete Friday decision in {path.name}")
    ids = pa.array(pd.unique(orders[SLOTS].dropna().to_numpy().ravel()))
    quotes = scan(path, ids)
    quotes = quotes[
        quotes.exchange_time.between(MARKS.clock[0], MARKS.clock[-1])
        & (quotes.exchange_time < quotes.expiry)
    ]
    validation.contracts(coin, quotes)
    orders.to_parquet(dest / f"{coin}_decisions.parquet", index=False)
    quotes.to_parquet(dest / f"{coin}_quotes.parquet", index=False)
    print(coin, len(orders), len(ids), len(quotes))


def observations(orders, quotes, prices, slots):
    """Build one record per active contract and hour. Keep each source timestamp."""
    rows = []
    for _, order in orders.iterrows():
        names = order[slots].unique()
        hours = prices.loc[order.entry : order.expiry].index
        hours = hours[hours < order.expiry]
        rows.append(
            pd.DataFrame(
                {
                    "exchange_time": hours.repeat(len(names)),
                    "contract": np.tile(names, len(hours)),
                    "expiry": order.expiry,
                }
            )
        )
    keys = pd.concat(rows, ignore_index=True)
    x = keys.merge(
        quotes.drop(columns="expiry"), on=["exchange_time", "contract"], how="left", validate="1:1"
    )
    fields = [
        "mark_price",
        "underlying_price",
        "delta",
        "strike",
        "mark_iv",
        "bid_price",
        "ask_price",
    ]
    x[fields] = x[fields].astype(float)
    stale = (
        ~np.isfinite(x.mark_price + x.delta + x.underlying_price)
        | (x.mark_price < 0)
        | (x.underlying_price <= 0)
    )
    x["estimated"] = stale
    # Carry the index of a single complete observation. Never splice fields from different quotes.
    last = x.index.to_series().mask(stale).groupby(x.contract).ffill()
    if last.isna().any():
        raise ValueError("Missing entry quote")
    x["source_time"] = x.exchange_time.iloc[last.astype(int)].array
    prev = x.loc[last[stale].astype(int)].reset_index(drop=True)
    gap = x.loc[stale].reset_index(drop=True)

    def spot(t):
        return prices.index_price.loc[t].to_numpy()

    fw = prev.underlying_price * spot(gap.exchange_time) / spot(prev.exchange_time)
    tau = (gap.expiry - gap.exchange_time) / pd.Timedelta(days=365)
    mark, delta = inverse_quote(
        fw,
        prev.strike,
        np.where(prev.optiontype == "C", 1, -1),
        prev.mark_iv.clip(lower=1e-8) * np.sqrt(tau),
    )
    for key, value in {
        "underlying_price": fw,
        "delta": delta,
        "mark_price": mark,
        "strike": prev.strike,
        "optiontype": prev.optiontype,
        "mark_iv": prev.mark_iv,
    }.items():
        x.loc[stale, key] = value.to_numpy()
    return x
