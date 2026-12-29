"""Fail before replay if a private input or the expected study helper is absent."""

import json
import socket
import sys
from pathlib import Path

import pytest

from papers.crypto_options_qf_2024.replication import comparison, run, validation


def test_study_helper_origins():
    root = Path(__file__).resolve().parents[1]
    for module in (run, comparison, validation):
        assert Path(module.__file__).resolve() == root / (module.__name__.split(".")[-1] + ".py")


def test_missing_controls(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "reference"
    folder.mkdir()
    with pytest.raises(FileNotFoundError, match="Missing comparison controls"):
        comparison.read_bundle(folder)
    (folder / "manifest.json").write_text(json.dumps({"version": 1, "tables": {"lost.csv": {}}}))
    with pytest.raises(FileNotFoundError, match="lost.csv"):
        comparison.read_bundle(folder)
    monkeypatch.setattr(sys, "argv", ["run", "--study", "report"])
    with pytest.raises(SystemExit) as exc:
        run.main()
    assert exc.value.code == 2 and "invalid choice" in capsys.readouterr().err


def test_missing_licensed_inputs(tmp_path, monkeypatch, capsys):
    def offline(*args, **kwargs):
        pytest.fail("Missing inputs must not trigger network or synthetic work")

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr(run, "offline", offline)
    dest = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["run", "--study", "tables", "--output", str(dest)])
    with pytest.raises(SystemExit) as exc:
        run.main()
    assert exc.value.code == 2
    stdout, stderr = capsys.readouterr()
    assert "Missing licensed inputs" in stderr and "--inputs" in stderr
    assert not stdout and not dest.exists()


@pytest.mark.parametrize("mode", ["--fixture", "--reference"])
def test_offline_runs_preserve_existing_output(tmp_path, monkeypatch, capsys, mode):
    baseline = tmp_path / "ledger.csv"
    baseline.write_text("unchanged")
    monkeypatch.setattr(sys, "argv", ["run", mode, "--output", str(tmp_path)])
    with pytest.raises(SystemExit) as exc:
        run.main()
    assert exc.value.code == 2 and "empty --output" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [baseline] and baseline.read_text() == "unchanged"
