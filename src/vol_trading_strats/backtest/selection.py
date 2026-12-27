"""Open-interest preference between the two neighbours of a strike or delta."""

import numpy as np
import pandas as pd


def liquid_bracket(chain: pd.DataFrame, levels: tuple[int, ...]) -> dict[str, str]:
    """Pair calls and puts at ATM. For delta legs, bracket each side separately."""
    clean = chain[
        (chain.mark_price > 0)
        & (chain.bid_price > 0)
        & (chain.ask_price >= chain.bid_price)
        & (chain.underlying_price > 0)
        & chain.delta.notna()
    ].copy()
    if clean.empty:
        return {}
    clean["open_interest"] = clean.open_interest.fillna(0)
    sides = {
        k: x.set_index("strike").sort_index() for k, x in clean.groupby("optiontype", observed=True)
    }
    oi = chain.open_interest.fillna(0)
    forward = (
        np.average(chain.underlying_price, weights=oi)
        if oi.sum() > 0
        else chain.underlying_price.median()
    )
    if not np.isfinite(forward):
        forward = clean.underlying_price.median()
    picks = {}
    if {"C", "P"} <= sides.keys():
        common = sides["C"].index.intersection(sides["P"].index)
        if len(common):
            candidates = {
                side[0]
                for side in (common[common <= forward][::-1], common[common >= forward])
                if len(side)
            }

            def rank(k):
                out = sides["P" if k <= forward else "C"]
                return (-out.at[k, "open_interest"], abs(k - forward), k)

            atm = min(candidates, key=rank)
            picks = {f"ATM {cp}": sides[cp].at[atm, "contract"] for cp in "CP"}
    for cp, rows in sides.items():
        delta = rows.delta.abs().to_numpy()
        for level in levels:
            diff = delta - level / 100
            near = []
            for group in (np.flatnonzero(diff <= 0), np.flatnonzero(diff >= 0)):
                if len(group):
                    near.append(group[np.argmin(np.abs(diff[group]))])
            j = min(near, key=lambda i: (-rows.open_interest.iat[i], abs(diff[i])))
            picks[f"{level}{cp}"] = rows.contract.iat[j]
    return picks
