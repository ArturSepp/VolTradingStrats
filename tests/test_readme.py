"""Run each README example from source and verify the hourly figure against lesson five."""

import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib
from urllib.parse import unquote, urlsplit

import numpy as np
import pandas as pd

import vol_trading_strats as vts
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
ALLOWED_IMPORTS = {
    "option_chain_analytics",
    "vol_trading_strats",
    "vol_trading_strats.synthetic",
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
    pairs = re.findall(r"^```python\n(.*?)^```\n\s*```text\n(.*?)^```$", README, re.M | re.S)
    assert len(pairs) == README.count("```python") == README.count("```text") == 2
    assert README.count("```") == 16
    assert pairs[1][1] == INVERSE
    required = (
        {"vts.long_calls", "vts.backtest_account_portfolio"},
        {"vts.short_straddles", "vts.inverse_orders", "vts.backtest_inverse"},
    )
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("SIGMA_STRATS_", "SS_", "PYTHON"))
    }
    for i, (source, expected) in enumerate(pairs):
        tree = ast.parse(source)
        calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        assert required[i] <= calls
        for node in ast.walk(tree):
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


def test_readme_contract() -> None:
    """Match the guide to package metadata and resolve anchors and repository files offline."""
    # PyPI 0.4.0 embeds this main-branch URL with its original three-account caption.
    # The compatibility image lives in Git only, outside the source distribution.
    legacy = ROOT / "docs/_static/inverse_straddles.png"
    if (ROOT / ".git").exists() or legacy.exists():
        assert sha256(legacy.read_bytes()).hexdigest() == (
            "67d7aef381ee69432de35f1ed9d4acf6d0679b30e00684da3edaa75464d32322"
        )
    chart = figures.INVERSE_CHART
    assert chart != legacy.name
    assert f"/docs/_static/{chart})" in README
    index = (ROOT / "docs/index.rst").read_text(encoding="utf-8")
    assert f".. figure:: _static/{chart}" in index

    headings = re.findall(r"^## (.+)$", README, re.M)
    assert [h.partition(" <a ")[0] for h in headings] == [
        "Why vol-trading-strats", "Installation", "Table of contents", "Statement of need",
        "Overview", "Five-minute quickstart", "Examples", "Testing", "Changelog",
        "Feedback & contributing", "Acknowledgments", "Citation", "Ecosystem", "License", "Disclaimer",
    ]
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    after_credit = README.split("Software citation:", 1)[1].split("\n\n", 1)[1]
    assert after_credit.splitlines()[0] == f"**{project['description']}**"

    anchors = set(re.findall(r'<a name="([^"]+)">', README))
    for title in re.findall(r"^#{1,6} (.+)$", README, re.M):
        text = title.partition(" <a ")[0].lower()
        anchors.add(re.sub(r"[^\w -]", "", text).replace(" ", "-"))
    prefixes = (
        "https://github.com/ArturSepp/VolTradingStrats/blob/main/",
        "https://raw.githubusercontent.com/ArturSepp/VolTradingStrats/main/",
    )
    for target in re.findall(r"\]\(([^)]*)\)", README):
        if target.startswith("#"):
            assert unquote(target[1:]) in anchors, target
            continue
        url = urlsplit(target)
        assert url.scheme == "https" and url.netloc, target
        for prefix in prefixes:
            if target.startswith(prefix):
                path = (ROOT / unquote(target[len(prefix):].split("#")[0].split("?")[0])).resolve()
                assert path.is_relative_to(ROOT) and path.is_file(), target

    install = README.split("## Installation\n", 1)[1].split("## Table of contents", 1)[0]
    floors = dict(re.findall(r"`([\w-]+)`\s+([\d.]+) or later", install))
    for package in ("option-chain-analytics", "qis", "vanilla-option-pricers"):
        assert f"{package}>={floors[package]}" in project["dependencies"]


def test_paper_readme_contract() -> None:
    """Check the study navigation, archive links and repository-only paper assets."""
    page = ROOT / "papers/crypto_options_qf_2024/README.md"
    text = page.read_text(encoding="utf-8")
    assert re.findall(r"^## (.+)$", text, re.M) == [
        "Which delta hedges an inverse option?",
        "Choose a starting point",
        "Run the study",
        "Replicate a figure",
        "Replicate the tables",
        "What readers can learn",
        "From a quote to a hedged account",
        "What has been reproduced",
        "Inputs and software",
        "Citation",
        "Further resources",
    ]
    assert "pip install vol-trading-strats" in text
    assert not re.search(r"\bVTS\b", text)
    inventory = json.loads((ROOT / "tools/inventory.json").read_text(encoding="utf-8"))
    repository = "https://github.com/ArturSepp/VolTradingStrats"
    for target in re.findall(r"\]\(([^)]+)\)", text):
        url = urlsplit(target)
        path = unquote(url.path)
        if url.scheme or url.netloc:
            assert url.scheme == "https" and url.netloc, target
            address = target.partition("#")[0]
            if address == repository:
                # GitHub assigns the repository README its own landing-page anchor.
                assert url.fragment == "readme" and (ROOT / "README.md").is_file()
                continue
            # The original verification cites a complete source revision, not a file.
            revision = "0b9af1a35022b24e16048b8d283b5006edf8413e"
            if target == f"{repository}/tree/{revision}":
                assert (ROOT / "README.md").is_file()
                continue
            if address.startswith(repository + "/"):
                prefix = "/ArturSepp/VolTradingStrats/blob/main/"
            elif address.startswith("https://raw.githubusercontent.com/ArturSepp/VolTradingStrats/"):
                prefix = "/ArturSepp/VolTradingStrats/main/"
            else:
                continue
            assert path.startswith(prefix), target
            file = (ROOT / path.removeprefix(prefix)).resolve()
        else:
            file = (page.parent / path).resolve() if path else page
            assert file.relative_to(ROOT).as_posix() in inventory, target
        assert file.is_relative_to(ROOT) and file.is_file(), target
        if url.fragment:
            headings = re.findall(r"^#{1,6} (.+)$", file.read_text(encoding="utf-8"), re.M)
            anchors = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}
            assert unquote(url.fragment) in anchors, target


def test_inverse_figure() -> None:
    """Compare every hourly NAV and reconcile the seven signed flows to the final account."""
    _, _, ledgers = inverse_straddles.calculate()
    chart = figures.inverse_chart(ledgers)
    assert len(chart.axes) == 2
    ax, flows = chart.axes
    assert ax.get_xlabel() == "Date (UTC)"
    assert ax.get_ylabel() == "NAV in coin"
    labels = ["Zero explicit fees", "1.5 bp", "3.5 bp", "5 bp"]
    assert list(ledgers) == labels
    assert ax.get_legend().get_title().get_text() == "Fee case"
    assert [text.get_text() for text in ax.get_legend().get_texts()] == labels
    for line, label in zip(ax.lines, labels, strict=True):
        expected = ledgers[label].hourly.nav[inverse_straddles.BOOK]
        assert line.get_label() == label
        assert pd.DatetimeIndex(line.get_xdata()).equals(expected.index)
        np.testing.assert_array_equal(line.get_ydata(), expected.to_numpy())

    hourly = ledgers["3.5 bp"].hourly
    assert flows.get_title(loc="left") == "Cumulative flows at a 3.5 bp hedge fee"
    assert flows.get_xlabel() == "Coin"
    assert flows.yaxis_inverted()
    assert [tick.get_text() for tick in flows.get_yticklabels()] == list(vts.FLOWS)
    widths = [bar.get_width() for bar in flows.patches]
    totals = [hourly[name][inverse_straddles.BOOK].sum() for name in vts.FLOWS]
    np.testing.assert_array_equal(widths, totals)
    assert [label.get_text() for label in flows.texts] == [f"{x:+z.3f}" for x in totals]
    assert abs(1 + sum(widths) - hourly.nav[inverse_straddles.BOOK].iloc[-1]) < 1e-10
