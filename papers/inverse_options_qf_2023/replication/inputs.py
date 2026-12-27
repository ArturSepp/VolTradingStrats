"""Time-aligned observations for the generated option panel."""
import numpy as np
import pandas as pd
from vol_trading_strats.synthetic import inverse_quote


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
