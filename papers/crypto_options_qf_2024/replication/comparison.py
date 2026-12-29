"""Compare QF aggregate rows without a price feed or a trading engine."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

KEYS = ["table", "coin", "series"]
DIGITS = {
    "total": 1,
    "cagr": 1,
    "vol": 1,
    "sharpe": 2,
    "maxdd": 0,
    "skew": 1,
    "alpha": 1,
    "beta": 2,
    "r2": 0,
}
UNITS = "percent (including R²), dimensionless Sharpe, skew and beta"
EXAMPLE = Path(__file__).with_name("example")


def read_bundle(folder, *, originals=None):
    """Read a trusted manifest. Reject extra files, rows, changed bytes and ambiguous units."""
    path = folder / "manifest.json"
    if not path.is_file():
        raise FileNotFoundError(f"Missing comparison controls at {path}. Supply a complete bundle.")
    manifest = json.loads(path.read_text(encoding="utf8"))
    specs = manifest["tables"]
    actual = {f.name for f in folder.glob("*.csv")}
    missing = sorted(set(specs) - actual)
    if missing:
        raise FileNotFoundError(f"Missing comparison controls in {folder}: {', '.join(missing)}")
    if manifest["version"] != 1 or set(specs) != actual:
        raise ValueError("Unexpected reference inventory")
    frames = {}
    for name, spec in specs.items():
        file = folder / name
        data = file.read_bytes()
        if originals is None and "source_sha256" not in spec:
            # Generated CSVs use canonical LF on both Windows and Unix checkouts.
            data = data.replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != spec["sha256"]:
            raise ValueError(f"Reference checksum mismatch for {name}")
        if not all(spec.get(k) for k in ("units", "precision", "scenario", "window_utc", "source")):
            raise ValueError(f"Missing provenance for {name}")
        if originals is not None:
            source = (originals / spec["source"]).resolve()
            if (
                not source.is_relative_to(originals.resolve())
                or hashlib.sha256(source.read_bytes()).hexdigest() != spec["source_sha256"]
            ):
                raise ValueError(f"Reference source changed for {name}")
        frame = pd.read_csv(file)
        if len(frame) != spec["rows"] or frame.empty:
            raise ValueError(f"Wrong row count for {name}")
        if set(KEYS) <= set(frame):
            if spec["units"] != UNITS or list(frame.columns) != KEYS + list(DIGITS):
                raise ValueError(f"Unexpected table units or columns for {name}")
            frame = frame.set_index(KEYS)
            if not frame.index.is_unique:
                raise ValueError(f"Duplicate rows for {name}")
            if not np.isfinite(frame.to_numpy()).all() or frame.index.to_frame().isna().any().any():
                raise ValueError(f"Invalid table values for {name}")
        frames[name] = frame
    if specs["published.csv"]["precision"] != DIGITS:
        raise ValueError("Unexpected print precision")
    return frames


def comparison(paper, archive, updated=None, expected=None):
    """One row per published cell, retaining unrounded values and separate pass flags."""
    frames = {"published": paper, "archive": archive}
    if updated is not None:
        frames.update(updated=updated, updated_baseline=expected)
    for label, frame in frames.items():
        if (
            not frame.index.is_unique
            or set(frame.index) != set(paper.index)
            or set(frame.columns) != set(DIGITS)
            or not np.isfinite(frame.to_numpy()).all()
        ):
            raise ValueError(f"Invalid {label} comparison grid")
    values = pd.concat(
        {
            name: grid.loc[paper.index, list(DIGITS)].rename_axis(columns="metric").stack()
            for name, grid in frames.items()
        },
        axis=1,
    ).reset_index()
    values["account"] = np.where(values.table.eq(2), "USD", values.coin)
    values["unit"] = np.where(values.metric.isin(["sharpe", "skew", "beta"]), "ratio", "%")
    values["decimals"] = values.metric.map(DIGITS)
    values["printed_match"] = (
        archive.loc[paper.index, list(DIGITS)].round(DIGITS).stack().to_numpy() == values.published
    )
    if updated is not None:
        values["updated_error"] = values.updated - values.updated_baseline
        values["updated_match"] = np.isclose(
            values.updated, values.updated_baseline, atol=1e-10, rtol=1e-10
        )
    return values


def example_report(dest):
    """Only the generated pair is eligible for the offline report."""
    data = read_bundle(EXAMPLE)
    if set(data) != {"published.csv", "archive_check.csv"}:
        raise ValueError("Expected only two generated tables")
    cells = comparison(data["published.csv"], data["archive_check.csv"])
    if len(cells) != 18 or set(cells.coin) != {"SIM"} or not cells.printed_match.all():
        raise ValueError("Unexpected synthetic comparison")
    dest.mkdir(parents=True, exist_ok=True)
    cells.insert(0, "source", "Synthetic fixture only. Historical comparison unavailable.")
    cells.to_csv(dest / "synthetic_comparison.csv", index=False)
    print(
        f"Synthetic comparison only. {len(cells)} cells match. Historical comparison unavailable."
    )
