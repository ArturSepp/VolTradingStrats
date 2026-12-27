"""Run each README example from source and verify the hourly figure against lesson five."""

import ast
import os
from pathlib import Path
import re
import subprocess
import sys

import numpy as np
import pandas as pd

from examples import inverse_straddles
from tools import figures

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
INVERSE = """59 rolls | first trade 2024-01-12 08:00 UTC
Cumulative flows in coin | 3.5 bp
  option             -0.159809555
  entry_vs_mark      +0.000000000
  option_fee         -0.039579759
  perp               +0.174011365
  execution          +0.000000000
  hedge_fee          -0.168796027
  funding            -0.000755043
Ending NAV in coin | initial NAV 1
  Zero explicit fees 1.015159528
  1.5 bp             0.896354814
  3.5 bp             0.805070980
  5 bp               0.742635935
"""
OUTPUTS = (
    INVERSE,
    "Trade level USD 10,000 | ending NAV USD 99,862.25\n"
    "Trade level USD 20,000 | ending NAV USD 99,724.50\n",
    "98 3 6\n",
)
ALLOWED_IMPORTS = {
    "option_chain_analytics",
    "vol_trading_strats",
    "vol_trading_strats.synthetic",
    "vol_trading_strats.backtest.inverse",
    "examples.replay_portfolio",
}

# Isolated processes ignore inherited path overrides. Select this source tree
# explicitly and keep each snippet's namespace independent of the test harness.
RUN = """
import socket
import sys
from pathlib import Path

def reject(*args, **kwargs):
    raise AssertionError("README examples must run offline")

socket.socket.connect = socket.getaddrinfo = reject
root = Path(sys.argv[1])
sys.path[:0] = [str(root), str(root / "src")]
source = sys.stdin.buffer.read().decode("utf-8")
exec(compile(source, "README.md", "exec"), {"__name__": "__main__"})
for name, mod in sys.modules.items():
    if name.split(".")[0] in ("vol_trading_strats", "examples") and getattr(mod, "__file__", None):
        assert Path(mod.__file__).resolve().is_relative_to(root), mod.__file__
"""


def test_readme_examples(tmp_path: Path) -> None:
    """Check all fences, public calls and printed precision in independent interpreters."""
    blocks = re.findall(r"^```python[ \t]*\n(.*?)^```[ \t]*$", README, re.M | re.S)
    assert len(blocks) == len(OUTPUTS)
    assert README.count("```") == 2 * (len(blocks) + 1)
    assert f"```text\n{INVERSE}```" in README
    assert "import vol_trading_strats as vts" in blocks[0]
    assert "long_calls" not in blocks[0]
    calls = {ast.unparse(n.func) for n in ast.walk(ast.parse(blocks[0])) if isinstance(n, ast.Call)}
    assert {"vts.short_straddles", "vts.inverse_orders", "vts.backtest_inverse"} <= calls
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("SIGMA_STRATS_", "SS_", "PYTHON"))
    }
    for i, (source, expected) in enumerate(zip(blocks, OUTPUTS, strict=True)):
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                assert all(alias.name in ALLOWED_IMPORTS for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0 and node.module in ALLOWED_IMPORTS
        directory = tmp_path / str(i)
        directory.mkdir()
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", RUN, str(ROOT)],
            input=source.encode("utf-8"),
            cwd=directory,
            env=env,
            capture_output=True,
        )
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        assert result.stdout.decode().replace("\r\n", "\n") == expected


def test_inverse_figure() -> None:
    """Compare every plotted UTC observation and legend label to the paid replays."""
    _, _, ledgers = inverse_straddles.calculate()
    chart = figures.inverse_chart(ledgers)
    (ax,) = chart.axes
    assert ax.get_xlabel() == "Date (UTC)"
    assert ax.get_ylabel() == "NAV in coin"
    labels = ["1.5 bp", "3.5 bp", "5 bp"]
    assert [text.get_text() for text in ax.get_legend().get_texts()] == labels
    for line, label in zip(ax.lines, labels, strict=True):
        expected = ledgers[label].hourly.nav["Short Straddle"]
        assert line.get_label() == label
        assert pd.DatetimeIndex(line.get_xdata()).equals(expected.index)
        np.testing.assert_array_equal(line.get_ydata(), expected.to_numpy())
