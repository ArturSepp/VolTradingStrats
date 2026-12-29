"""Offline selection of the out-of-sample reader. No external files or providers."""

import pytest


def test_qf_reader_defaults_to_oca_with_explicit_rollback(monkeypatch, tmp_path):
    from papers.crypto_options_qf_2024.replication import oca_history, trades

    monkeypatch.setattr(oca_history, "_oca", lambda coin, raw: ("oca", coin, raw))
    monkeypatch.setattr(trades, "reconstruct", lambda coin, raw: ("legacy", coin, raw))
    assert oca_history.reconstruct("BTC", tmp_path) == ("oca", "BTC", tmp_path)
    assert oca_history.reconstruct("ETH", tmp_path, reader="legacy") == ("legacy", "ETH", tmp_path)
    with pytest.raises(ValueError, match="reader"):
        oca_history.reconstruct("BTC", tmp_path, reader="other")


def test_oca_failure_never_falls_back(monkeypatch, tmp_path):
    from papers.crypto_options_qf_2024.replication import oca_history, trades

    def unavailable(*args):
        raise ImportError("missing reader")

    monkeypatch.setattr(oca_history, "_oca", unavailable)
    monkeypatch.setattr(trades, "reconstruct", lambda *args: pytest.fail("unexpected fallback"))
    with pytest.raises(ImportError, match="missing reader"):
        oca_history.reconstruct("ETH", tmp_path)


def test_run_oos_selects_each_coin_and_preserves_old_runs(monkeypatch, tmp_path):
    from papers.crypto_options_qf_2024.replication import oca_history, study

    calls = []
    monkeypatch.setattr(oca_history, "_oca", lambda coin, raw: (coin, raw, "prices"))
    monkeypatch.setattr(study, "weekly", lambda *args: calls.append(args))
    out = tmp_path / "run"
    oca_history.run_oos(tmp_path, out)
    assert calls == [(c, c, tmp_path, "prices", oca_history.OOS, out / "oos" / c) for c in ("BTC", "ETH")]
    with pytest.raises(FileExistsError):
        oca_history.run_oos(tmp_path, out)
    assert len(calls) == 2


@pytest.mark.parametrize("study_name", ["oos", "all"])
@pytest.mark.parametrize("reader", [None, "oca", "legacy"])
def test_study_cli_routes_weekly_accounts(monkeypatch, tmp_path, study_name, reader):
    import sys

    from papers.crypto_options_qf_2024.replication import (
        archive,
        oca_history,
        run,
        study,
        trades,
        validation,
    )

    raw = tmp_path / "raw"
    sources = {"oos": raw, "projection": None, "archive": None, "raw": None}
    if study_name == "all":
        sources["marks"] = tmp_path / "marks"
    monkeypatch.setattr(validation, "paths", lambda *args: sources)
    monkeypatch.setattr(run, "archived_tables", lambda *args: None)
    monkeypatch.setattr(archive, "CASES", ())
    monkeypatch.setattr(study, "marks", lambda *args, **kwargs: None)
    monkeypatch.setattr(oca_history, "_oca", lambda coin, root: ("oca", coin, root))
    monkeypatch.setattr(trades, "reconstruct", lambda coin, root: ("legacy", coin, root))
    calls = []
    monkeypatch.setattr(study, "weekly", lambda *args: calls.append(args))
    args = ["run", "--study", study_name, "--output", str(tmp_path)]
    if reader:
        args.extend(["--reader", reader])
    monkeypatch.setattr(sys, "argv", args)
    run.main()
    assert calls == [
        (coin, reader or "oca", coin, raw, oca_history.OOS, tmp_path / "oos" / coin)
        for coin in ("BTC", "ETH")
    ]


def test_cli_rejects_reader_outside_weekly_study(monkeypatch, capsys):
    import sys

    from papers.crypto_options_qf_2024.replication import run

    monkeypatch.setattr(sys, "argv", ["run", "--study", "marks", "--reader", "legacy"])
    with pytest.raises(SystemExit) as exc:
        run.main()
    assert exc.value.code == 2
    assert "--reader requires" in capsys.readouterr().err


def test_compact_price_columns_are_source_fields(monkeypatch, tmp_path):
    """The archive and the accounting output use different market column names."""
    import sys
    from types import SimpleNamespace

    import pandas as pd

    from papers.crypto_options_qf_2024.replication import oca_history as adapter

    class Captured(Exception):
        pass

    def read(path, *, columns):
        if path.name == "price_BTC.parquet":
            assert set(columns) == {
                "index_price", "interest_1h", "interest_8h", "prev_index_price",
                "perp", "perp_obs", "mark_proxy", "delivery",
            }
            raise Captured
        return pd.DataFrame()

    monkeypatch.setitem(sys.modules, "option_chain_analytics.deribit_history",
                        SimpleNamespace(read_history_inputs=None))
    monkeypatch.setattr(pd, "read_csv", lambda *args, **kwargs: pd.DataFrame())
    monkeypatch.setattr(pd, "read_parquet", read)
    monkeypatch.setattr(adapter, "_expand", lambda *args: (None, None))
    with pytest.raises(Captured):
        adapter.read_compact(tmp_path, "BTC", adapter.OOS.clock)
