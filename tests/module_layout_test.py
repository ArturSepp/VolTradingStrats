"""Enforce the boundary between pytest, development runners, and production."""

import ast
import re
import subprocess
import tomllib
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "src" / "vol_trading_strats"
PAPERS = ROOT / "papers"
EXAMPLES = ROOT / "examples"
TESTS = ROOT / "tests"
RUN_DIRS = {"run", "runners"}


def _paper_files():
    """Include staged and new public files, even if a tracked path is now ignored."""
    if not (ROOT / ".git").exists():  # Unpacked source distribution.
        return [p for p in PAPERS.rglob("*") if p.is_file()]
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "papers"],
        cwd=ROOT,
    ).decode("utf8")
    return [ROOT / name for name in paths.split("\0") if name]


def _modules():
    for root in (CORE, EXAMPLES, TESTS):
        yield from sorted(root.rglob("*.py"))
    yield from (path for path in _paper_files() if path.suffix == ".py")


def _module_name(path: Path) -> str:
    base = CORE.parent if path.is_relative_to(CORE) else ROOT
    return ".".join(path.relative_to(base).with_suffix("").parts).removesuffix(".__init__")


LEGACY_DISPATCHERS = {
    "LocalTest",
    "LocalTests",
    "UnitTest",
    "UnitTests",
    "local_test",
    "run_local_test",
    "run_unit_test",
    "unit_test",
}
RUNNER_DEFINITIONS = {"Locals", "run_local"}
PUBLIC_TUTORIALS = {
    EXAMPLES / "first_success.py",
    EXAMPLES / "multi_leg.py",
    EXAMPLES / "replay_portfolio.py",
    EXAMPLES / "execution_sensitivity.py",
    EXAMPLES / "inverse_straddles.py",
    EXAMPLES / "volatility_risk_premium.py",
    EXAMPLES / "skew_risk_premium.py",
    EXAMPLES / "convexity_risk_premium.py",
    EXAMPLES / "account_sizing.py",
    EXAMPLES / "delta_hedge.py",
    EXAMPLES / "portfolio_rolls.py",
    EXAMPLES / "perp_vs_futures.py",
}
RISK_HELPER = EXAMPLES / "_risk_premium.py"
USES_RISK_HELPER = {
    EXAMPLES / "volatility_risk_premium.py": {"realised_vol"},
    EXAMPLES / "skew_risk_premium.py": {"controlled_smile"},
    EXAMPLES / "convexity_risk_premium.py": {"controlled_smile", "fee_cases"},
}


def _tree(path: Path) -> ast.Module:
    """Parse one Python module."""
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _definitions(path: Path) -> set[str]:
    """Return top-level class and function names."""
    return {
        node.name
        for node in _tree(path).body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _has_test_candidate(path: Path) -> bool:
    """Return whether a module defines a pytest-collectable test."""
    return any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
        for node in ast.walk(_tree(path))
    )


def _is_main_guard(node: ast.AST) -> bool:
    """Return whether a node is an executable main guard."""
    return (
        isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Name)
        and node.test.left.id == "__name__"
        and len(node.test.ops) == 1
        and isinstance(node.test.ops[0], ast.Eq)
        and len(node.test.comparators) == 1
        and isinstance(node.test.comparators[0], ast.Constant)
        and node.test.comparators[0].value == "__main__"
    )


def _has_main_guard(path: Path) -> bool:
    """Return whether a module has a top-level executable main guard."""
    return any(_is_main_guard(node) for node in _tree(path).body)


def _main_calls_run_local_directly(path: Path) -> bool:
    """Return whether the sole main statement is ``run_local(local=Locals.*)``."""
    guards = [node for node in _tree(path).body if _is_main_guard(node)]
    if len(guards) != 1 or len(guards[0].body) != 1:
        return False
    statement = guards[0].body[0]
    if not (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Name)
        and statement.value.func.id == "run_local"
    ):
        return False
    return any(
        keyword.arg == "local"
        and isinstance(keyword.value, ast.Attribute)
        and isinstance(keyword.value.value, ast.Name)
        and keyword.value.value.id == "Locals"
        for keyword in statement.value.keywords
    )


def _dependencies(tree: ast.Module, path: Path):
    """Resolve imports inside functions, package-relative names and literal launch targets."""
    package = _module_name(path)
    if path.name != "__init__.py":
        package = package.rpartition(".")[0]
    loaders = {"import_module", "__import__", "run_module"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            loaders.update(a.asname for a in node.names if a.name in loaders and a.asname)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            if node.level:
                base = resolve_name(base, package)
            yield base
            for a in node.names:
                if a.name != "*":
                    yield f"{base}.{a.name}"
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name in loaders:
                arg = (
                    node.args[0]
                    if node.args
                    else next(
                        (kw.value for kw in node.keywords if kw.arg in {"name", "mod_name"}), None
                    )
                )
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    yield resolve_name(arg.value, package)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield from re.findall(r"(?:^|\s)-m\s+([\w.]+)", node.value)


def _forbidden(target: str) -> bool:
    parts = target.split(".")
    if parts[0] == RISK_HELPER.stem or parts[0] in {p.stem for p in PUBLIC_TUTORIALS}:
        return True
    if parts[0] == "vol_trading_strats":
        parts = parts[1:]
    return bool({"papers", "my_projects", "examples", "tests", "agents", "local_path"} & set(parts))


def _tutorial_forbidden(path: Path, target: str) -> bool:
    if path in USES_RISK_HELPER:
        base, _, member = target.removeprefix("examples.").partition(".")
        allowed = {"", "decision_panel", "market", "replay"} | USES_RISK_HELPER[path]
        if base == RISK_HELPER.stem and member in allowed:
            return False
    return _forbidden(target)


def test_tutorial_helper_is_the_only_permitted_sibling():
    tree = ast.parse("import inverse_straddles\nfrom .multi_leg import market")
    for lesson in USES_RISK_HELPER:
        rejected = {n for n in _dependencies(tree, lesson) if _tutorial_forbidden(lesson, n)}
        assert rejected == {"inverse_straddles", "examples.multi_leg", "examples.multi_leg.market"}
        assert _tutorial_forbidden(lesson, "_risk_premium.unapproved")
    assert _tutorial_forbidden(EXAMPLES / "skew_risk_premium.py", "_risk_premium.realised_vol")
    assert _tutorial_forbidden(EXAMPLES / "volatility_risk_premium.py", "_risk_premium.controlled_smile")
    assert _tutorial_forbidden(EXAMPLES / "convexity_risk_premium.py", "_risk_premium.realised_vol")
    assert _tutorial_forbidden(EXAMPLES / "skew_risk_premium.py", "_risk_premium.fee_cases")
    for path in (PUBLIC_TUTORIALS - USES_RISK_HELPER.keys()) | {RISK_HELPER}:
        assert _tutorial_forbidden(path, "_risk_premium")
        assert _tutorial_forbidden(path, "examples._risk_premium.market")
    assert _forbidden("_risk_premium")


def test_pytest_modules_are_automated() -> None:
    """Keep test modules collectable and free of executable runners."""
    modules = [p for p in _modules() if p.name.endswith("_test.py") or p.name.startswith("test_")]
    failures = []
    for path in modules:
        relative = path.relative_to(ROOT).as_posix()
        if "tests" not in path.relative_to(ROOT).parts:
            failures.append(f"{relative}: pytest modules must live below tests/")
        if not _has_test_candidate(path):
            failures.append(f"{relative}: no pytest test candidate")
        if _has_main_guard(path):
            failures.append(f"{relative}: pytest modules cannot be executable runners")
    assert len(modules) >= 3, "the automated suite unexpectedly disappeared"
    assert not failures, failures


def test_inventory():
    import json
    manifest = json.loads((ROOT/"tools"/"inventory.json").read_text())
    assert {f.relative_to(ROOT).as_posix() for f in _modules()} == {
        n for n in manifest if n.endswith(".py") and not n.startswith("tools/") and not n.startswith("docs/")
    }
    assert len(list(CORE.rglob("*.py"))) == 22
    assert len(PUBLIC_TUTORIALS) == 12
    assert set(EXAMPLES.glob("*.py")) == PUBLIC_TUTORIALS | {RISK_HELPER}


def test_production_modules_do_not_own_development_dispatchers() -> None:
    """Keep production independent of source-only development runners."""
    failures = []
    for path in _modules():
        relative_parts = path.relative_to(ROOT).parts
        if "tests" in relative_parts or RUN_DIRS.intersection(relative_parts):
            continue
        relative = path.relative_to(ROOT).as_posix()
        definitions = _definitions(path)
        if path in PUBLIC_TUTORIALS:
            if not RUNNER_DEFINITIONS <= definitions or LEGACY_DISPATCHERS & definitions:
                failures.append(f"{relative}: expected Locals and run_local")
        elif (LEGACY_DISPATCHERS | RUNNER_DEFINITIONS) & definitions:
            failures.append(f"{relative}: owns a development dispatcher")
        if _has_main_guard(path) and path not in PUBLIC_TUTORIALS:
            cli = PAPERS / "crypto_options_qf_2024" / "replication" / "run.py"
            guards = [node for node in _tree(path).body if _is_main_guard(node)]
            if (
                path != cli
                or "main" not in definitions
                or len(guards) != 1
                or ast.unparse(guards[0].body) != "main()"
            ):
                failures.append(f"{relative}: owns an executable development runner")
        if any(RUN_DIRS.intersection(name.split(".")) for name in _dependencies(_tree(path), path)):
            failures.append(f"{relative}: imports source-only run code")
    assert not failures, failures


def test_public_tutorials_dispatch_one_local_case():
    assert len(PUBLIC_TUTORIALS) == 12
    for path in PUBLIC_TUTORIALS:
        assert path.parent == EXAMPLES and path.is_file()
        module = _tree(path)
        guards = [node for node in module.body if _is_main_guard(node)]
        assert len(guards) == 1 and not guards[0].orelse
        assert _main_calls_run_local_directly(path)
        assert "main" not in _definitions(path)
        assert not _has_test_candidate(path)
    for path in PUBLIC_TUTORIALS | {RISK_HELPER}:
        assert not any(_tutorial_forbidden(path, name) for name in _dependencies(_tree(path), path))


def test_engine_import_boundary():
    assert (CORE / "__init__.py").is_file()
    assert not (ROOT / "vol_trading_strats" / "__init__.py").exists()
    failures = [
        (str(path.relative_to(ROOT)), name)
        for path in CORE.rglob("*.py")
        for name in _dependencies(_tree(path), path)
        if _forbidden(name)
    ]
    assert not failures, failures


def test_import_checker_handles_lazy_relative_and_dynamic_imports():
    path = CORE / "backtest" / "example.py"
    tree = ast.parse(
        "def f():\n"
        "    from .. import my_projects\n"
        "    import papers.local_path\n"
        "    from importlib import import_module as load\n"
        "    load('.tests', __package__)\n"
        "    __import__('examples.demo')\n"
        "    cmd = 'python -m agents.report'\n"
    )
    rejected = {n for n in _dependencies(tree, path) if _forbidden(n)}
    assert rejected == {
        "vol_trading_strats." + "my_projects",
        "papers.local_path",
        "vol_trading_strats.backtest.tests",
        "examples.demo",
        "agents.report",
    }


def test_no_flat_research_imports_or_path_overrides():
    retired = tuple(
        "vol_trading_strats." + name
        for name in (
            "my_projects",
            "local_path",
            "examples",
            "tests",
            "backtest.analysis",
            "backtest.run",
            "backtest.tests",
            "backtest.reports.run",
        )
    )
    failures = []
    for path in _modules():
        tree = _tree(path)
        for name in _dependencies(tree, path):
            if any(name == old or name.startswith(old + ".") for old in retired):
                failures.append((path, name))
        if path != Path(__file__).resolve():
            # Also catch launch strings, code in subprocesses and old runner docstrings.
            for node in ast.walk(tree):
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                if any(re.search(r"\b" + re.escape(old) + r"\b", node.value) for old in retired):
                    failures.append((path, node.lineno))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "path"
                and isinstance(node.value, ast.Name)
                and node.value.id == "sys"
            ):
                failures.append((path, node.lineno))
    assert not failures, failures


def test_source_roots_and_paper_direction():
    assert not list(EXAMPLES.rglob("__init__.py"))
    assert {f.name for f in PAPERS.iterdir() if f.is_dir() and f.name != "__pycache__"} == {"crypto_options_qf_2024"}
    study = PAPERS / "crypto_options_qf_2024" / "replication"
    assert not (study / "reference").exists()
    for path in TESTS.rglob("*.py"):
        # Check imports in both Python statements and subprocess snippets.
        assert not re.search(r"(?m)^\s*(?:from|import)\s+papers\b", path.read_text("utf8"))
    assets = {
        path.relative_to(study.parent).as_posix()
        for path in _paper_files()
        if path.is_relative_to(study.parent) and path.suffix not in {".py", ".pyc"}
        and "__pycache__" not in path.parts
    }
    expected = {
        "README.md", "figure-2.png", "replication/README.md", "replication/EXHIBITS.md",
        "replication/DERIBIT_HISTORY.md", "replication/market.json",
        "replication/example/archive_check.csv", "replication/example/published.csv",
        "replication/example/manifest.json",
    }
    # The manuscript is available in the checkout but excluded from the sdist.
    if (ROOT / ".git").exists() or (study.parent / "paper").exists():
        expected |= {
            "paper/btc_inverse_options.tex", "paper/btc_inverse_options.pdf", "paper/references.bib",
            "paper/figures/BTC_coin_regimes.pdf", "paper/figures/ETH_coin_regimes.pdf",
            "paper/figures/call_overwrite.pdf", "paper/figures/delta_comp.pdf",
            "paper/figures/funded_put.pdf", "paper/figures/funding_rates.pdf",
            "paper/figures/pnl_comp.pdf", "paper/figures/straddle_coin.pdf",
            "paper/figures/straddle_usd.pdf",
        }
    assert assets == expected
    assert all((study.parent / name).is_file() for name in expected)
    assert {f.name for f in (study/"example").glob("*.csv")} == {"published.csv", "archive_check.csv"}
    assert not any(p.suffix in {".parquet", ".feather", ".pkl", ".db"} for p in _study_files())


def _study_files():
    yield from _paper_files()
    for folder in (CORE, TESTS, EXAMPLES):
        yield from (p for p in folder.rglob("*") if p.is_file())


def test_imports_resolve_to_src():
    import vol_trading_strats
    from vol_trading_strats.backtest import strategies_config

    assert Path(vol_trading_strats.__file__).resolve() == CORE / "__init__.py"
    assert Path(strategies_config.__file__).resolve() == CORE / "backtest/strategies_config.py"


def test_only_core_is_discoverable():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8-sig"))
    find = config["tool"]["setuptools"]["packages"]["find"]
    assert find["where"] == ["src"]
    assert find["include"] == ["vol_trading_strats", "vol_trading_strats.*"]
    assert not any(
        (CORE / name).exists() for name in ("my_projects", "papers", "examples", "tests")
    )
