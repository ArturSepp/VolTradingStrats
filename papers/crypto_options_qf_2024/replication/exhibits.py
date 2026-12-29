"""Portable QF exhibit registry. Select files by identity before computing any statistic."""

import json
from pathlib import Path, PureWindowsPath

import numpy as np
import pandas as pd

from . import validation
from .specs import strategies
from .tables import metrics

EXHIBITS = tuple(
    f"{kind}-{number}"
    for kind, count in (("figure", 9), ("table", 5))
    for number in range(1, count + 1)
)
OFFLINE = "Use --exhibit figure-1 --output NEW_DIRECTORY or --reference offline."


def require_file(root, name):
    """Use a single local basename and reject links out of the selected root."""
    path = root / name
    if not path.is_file() or path.resolve().parent != root.resolve():
        raise ValueError(f"Missing local input {path}")
    return path


def read_prices(path, clock, columns):
    """Require the complete declared UTC clock, including both endpoints."""
    frame = pd.read_csv(path, index_col=0, parse_dates=True)
    if frame.empty or not isinstance(frame.index, pd.DatetimeIndex):
        raise ValueError(f"{path.name} requires UTC timestamps")
    validation.utc(frame.index, path.name)
    if not frame.index.as_unit("ns").equals(clock.as_unit("ns")):
        raise ValueError(f"Missing or shifted UTC timestamp in {path.name}")
    if set(frame.columns) != set(columns):
        raise ValueError(f"{path.name} requires columns {', '.join(columns)}")
    if not all(pd.api.types.is_numeric_dtype(frame[key]) for key in columns):
        raise ValueError(f"Expected numerical observations in {path.name}")
    return frame.loc[:, columns]


def nav_table(marks, archive, table=None):
    """Read only table, coin and source. No saved performance measures enter metrics."""
    from .archive import CLOCK

    catalogue = require_file(marks, "archive_check.csv")
    files = pd.read_csv(catalogue, usecols=["table", "coin", "source"]).drop_duplicates()
    numbers = range(1, 6) if table is None else (table,)
    if table is not None:
        files = files.loc[files.table == table].copy()
    required = {(n, coin) for n in numbers for coin in ("BTC", "ETH")}
    if (
        set(zip(files.table, files.coin, strict=True)) != required
        or len(files) != len(required)
        or files.source.isna().any()
    ):
        raise ValueError("archive_check.csv needs one unique source for each table and coin")
    rows = {}
    seen = set()
    for number, coin, source in files[["table", "coin", "source"]].itertuples(index=False):
        name = PureWindowsPath(str(source)).name
        if not name.lower().endswith(".csv") or name.casefold() in seen or ":" in name:
            raise ValueError(f"Invalid or repeated NAV source for table {number} {coin}")
        seen.add(name.casefold())
        columns = [coin, *strategies(number)]
        path = require_file(archive, name)
        hourly = read_prices(path, CLOCK, columns)
        if not np.isfinite(hourly.to_numpy()).all() or hourly.le(0).any().any():
            raise ValueError(f"Expected positive, finite NAVs in {name}")
        rows[int(number), coin] = metrics(hourly.iloc[::24])
    result = pd.concat(rows, names=["table", "coin", "series"]).sort_index()
    if not np.isfinite(result.to_numpy()).all():
        raise ValueError("Undefined NAV statistic. Check variation and the benchmark.")
    return result


def generate(exhibit: str, manifest: Path | None, output: Path):
    """Write one exhibit only after all of its checks have succeeded."""
    if exhibit not in EXHIBITS:
        raise ValueError(f"Unknown exhibit {exhibit}")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose an empty --output directory.")
    kind, index = exhibit.split("-")
    number = int(index)
    figure = None
    if kind == "figure" and number <= 2:
        from .model_figures import model_figure

        figure, frames = model_figure(number)
        source = "Model illustration, no observations"
    else:
        if manifest is None:
            raise ValueError(f"{exhibit} requires --inputs with a private copy of market.json")
        action = "tables" if kind == "table" else "panels"
        roots = validation.paths(action, output, manifest)
        synthetic = validation.read_manifest(manifest).get("synthetic", False)
        source = (
            "Synthetic example only" if synthetic else "Supplied inputs, historical parity open"
        )
        if kind == "table":
            frames = {"statistics": nav_table(roots["marks"], roots["archive"], number)}
        else:
            from .panels import panel_figure

            figure, frames = panel_figure(number, roots["panels"], source)
    output.mkdir(exist_ok=True, parents=True)
    for name, frame in frames.items():
        frame.to_csv(output / f"{name}.csv")
    if figure is not None:
        figure.savefig(output / f"{exhibit}.png", dpi=150)
    record = {"exhibit": exhibit, "source": source, "rows": {k: len(v) for k, v in frames.items()}}
    (output / "result.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf8")
    print(f"{exhibit} | {source} | {output}")
