"""Boundary checks for the public study and the inverse tutorial."""

import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import vol_trading_strats as vts
from examples import execution_sensitivity
from papers.crypto_options_qf_2024.replication import run, validation
from vol_trading_strats.synthetic import inverse_panel


def test_explicit_manifest_only(monkeypatch, tmp_path):
    for name in ("SS_REFERENCE_ROOT", "SS_TARDIS_ROOT", "SS_ARCHIVE_ROOT"):
        monkeypatch.setenv(name, str(tmp_path))
    # No implicit lookup even if an old environment has complete-looking files.
    (tmp_path / "ETH_freq_H.feather").touch()
    (tmp_path / "BTC_freq_H.feather").touch()
    with pytest.raises(ValueError) as err:
        validation.paths("prepare", tmp_path, None)
    assert "BTC_freq_H.feather" in str(err.value)
    assert "--inputs" in str(err.value)


def test_tutorial_mark_ledger_matches_paper():
    data, orders = inverse_panel()
    fills, _ = execution_sensitivity.compare(data, orders)
    book, stats = run.offline()
    pd.testing.assert_frame_equal(book.hourly, fills[vts.Price.MARK].hourly, check_exact=True)
    pd.testing.assert_frame_equal(book.rolls, fills[vts.Price.MARK].rolls, check_exact=True)
    assert stats.shape == (2, 9) and np.isfinite(stats.to_numpy()).all()


def test_study_import_without_renderers():
    code = """
import sys
for name in ("pybloqs", "pypdf", "sqlalchemy", "pyarrow"):
    sys.modules[name] = None
from vol_trading_strats import backtest_account_portfolio, backtest_inverse
from papers.crypto_options_qf_2024.replication import run
assert callable(run.offline)
assert callable(backtest_inverse) and callable(backtest_account_portfolio)
"""
    subprocess.run([sys.executable, "-B", "-c", code],
                   cwd=Path(__file__).resolve().parents[4], check=True)
