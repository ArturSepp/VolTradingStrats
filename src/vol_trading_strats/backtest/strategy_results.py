"""Public research views and the projection to dated model instructions."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .model_portfolio import MODEL_PORTFOLIO_COLUMNS


@dataclass(frozen=True)
class StrategyResults:
    """Five views shared by strategy selectors.

    * summary groups overlapping opportunities by entry DTE. Mean and median
      gross mark returns use observed returns only. Settled packages count
      as closed without a mark return. Unresolved counts distinguish open
      trades from missing scheduled exits.
    * opportunities has one row per decision and expiry package. package_id is
      stable across changes in future data. selected determines the portfolio.
    * portfolio_options expands each selected package into its legs, including
      contract, strike, expiry, target_delta, realised delta, signed ratio and
      the observed package outcome.
    * contracts retains ticker repetitions in opening and declared leg order.
    * model_portfolio projects only dated instructions known at each event.

    Single-leg selectors store leg fields inline. For multiple legs, supply
    leg_details keyed by package_id in declared leg order with distinct leg_id
    values. The optional rejections table records decision times, expiries
    and reasons for incomplete packages. No account sizing, execution costs
    or hedges enter these views.
    """

    summary: pd.DataFrame
    opportunities: pd.DataFrame
    leg_details: pd.DataFrame | None = field(default=None, kw_only=True, repr=False)
    rejections: pd.DataFrame = field(default_factory=pd.DataFrame, kw_only=True, repr=False)

    @property
    def portfolio_options(self) -> pd.DataFrame:
        """Selected legs in order of opening, with the package outcome for research."""
        chosen = self.opportunities.loc[self.opportunities["selected"]].copy()
        chosen = chosen.sort_values("entry_time", kind="stable")
        rolls = range(1, len(chosen) + 1)
        if self.leg_details is None:
            # Preserve the original two-argument LongCallResults constructor.
            if "ratio" not in chosen:
                chosen["ratio"] = 1.0
            prefix = "LC"
            if "right" in chosen:
                prefix = chosen.ratio.gt(0).map({True: "L", False: "S"}) + chosen.right
            # New study fields follow all original single-leg columns.
            at = (
                chosen.columns.get_loc("target_delta") + 1
                if "target_delta" in chosen
                else len(chosen.columns)
            )
            chosen.insert(at, "roll_id", rolls)
            chosen.insert(at + 1, "trade_id", prefix + chosen.roll_id.astype(str))
            return chosen

        chosen["roll_id"] = rolls
        legs = self.leg_details
        if legs.duplicated(["package_id", "leg_id"]).any():
            raise ValueError("Duplicate leg_id within a package")
        if not chosen.package_id.isin(legs.package_id).all():
            raise ValueError("Missing legs for selected package")
        positions = chosen.merge(legs, on="package_id", how="left", validate="one_to_many")
        positions["trade_id"] = positions.roll_id.astype(str) + "_" + positions.leg_id.astype(str)
        if positions.trade_id.duplicated().any():
            raise ValueError("Leg identifiers must produce unique trade IDs")
        return positions

    @property
    def contracts(self) -> list[str]:
        """Selected tickers in opening and declared leg order, including repeats."""
        return self.portfolio_options.contract.tolist()

    @property
    def model_portfolio(self) -> pd.DataFrame:
        """Replay instructions only. An unavailable scheduled exit blocks replay."""
        positions = self.portfolio_options
        metadata = [] if self.leg_details is None else ["package_id", "leg_id", "roll_id"]
        rows = []
        for lot in positions.itertuples(index=False):
            if lot.status == "missing_exit":
                raise ValueError(f"Missing scheduled exit mark for {lot.contract}")
            if lot.status not in ("open", "closed", "settled"):
                raise ValueError(f"Unknown outcome for {lot.contract}")
            size = lot.ratio * getattr(lot, "allocation", 1.0)
            fields = (lot.trade_id, lot.contract, size, *(getattr(lot, c) for c in metadata))
            rows.append((lot.entry_time, "add", *fields))
            if lot.status in ("closed", "settled"):
                rows.append((lot.exit_time, "close", *fields))
        # Stable ties keep the declared leg order within each action.
        rows.sort(key=lambda row: (row[0], row[1] == "add"))
        return pd.DataFrame(rows, columns=[*MODEL_PORTFOLIO_COLUMNS, *metadata])
