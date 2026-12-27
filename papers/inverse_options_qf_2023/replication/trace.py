"""Keep paper orders and ratios independent of the account's net executed lots."""

import pandas as pd


def instructions(orders, quotes, books, selection):
    weights = pd.DataFrame(
        [(series, leg, ratio) for series, legs in books.items() for leg, ratio in legs.items()],
        columns=["series", "leg", "ratio"],
    )
    fields = [
        "entry",
        "expiry",
        *[
            key
            for key in ("tenor", "forward_source", "prior_volume", "roll_forward")
            if key in orders
        ],
    ]
    legs = orders.melt(
        id_vars=fields,
        value_vars=weights.leg.unique().tolist(),
        var_name="leg",
        value_name="contract",
    )
    columns = ["exchange_time", "expiry", "contract", "source_time", "strike", "delta", "estimated"]
    columns += [k for k in ("open_interest", "age_hr", "trade_seq") if k in quotes]
    entry = legs.merge(
        quotes[columns],
        left_on=["entry", "expiry", "contract"],
        right_on=["exchange_time", "expiry", "contract"],
        how="left",
        validate="m:1",
    )
    if entry.source_time.isna().any() or entry.source_time.gt(entry.entry).any():
        raise ValueError("Missing or future option at selection")
    if "forward_source" in entry and entry.forward_source.ge(entry.entry).any():
        raise ValueError("Forward must precede selection")
    if selection == "interest":
        entry["reason"] = entry.leg.str.startswith("ATM").map(
            {
                True: "Common strike bracketing forward, prefer OTM open interest",
                False: "Bracket absolute delta by side, prefer open interest",
            }
        )
    elif selection == "volume":
        entry["reason"] = "Highest prior 24h pair volume, then nearest prior forward"
    elif selection == "fixture":
        entry["reason"] = "Predetermined synthetic pair"
    else:
        raise ValueError("Unknown selection rule")
    return (
        entry.drop(columns="exchange_time")
        .merge(weights, on="leg")
        .sort_values(["entry", "series", "leg"])
    )
