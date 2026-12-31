import tomllib
from pathlib import Path

project = "VolTradingStrats"
author = "Artur Sepp and contributors"
release = tomllib.loads(
    (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
)["project"]["version"]
html_title = f"VolTradingStrats {release}"
html_theme = "alabaster"
html_theme_options = {"show_powered_by": False, "fixed_sidebar": True}
html_static_path = ["_static"]
html_copy_source = False
html_show_sourcelink = False
html_show_sphinx = False
html_css_files = ["guide.css"]
exclude_patterns = ["_build"]

# These three pages opened in a browser on 2026-12-30 but returned HTTP 403 to Sphinx.
linkcheck_ignore = [
    r"^https://doi\.org/10\.1080/14697688\.2024\.2364804$",
    r"^https://support\.deribit\.com/hc/en-us/articles/25944746248989-Fees$",
    r"^https://support\.deribit\.com/hc/en-us/articles/31424939096093-Inverse-Options$",
]

extensions = ["sphinx.ext.autodoc", "sphinx.ext.napoleon"]
autodoc_member_order = "bysource"
autodoc_typehints_format = "short"
napoleon_use_ivar = True


def _tuple_docs(app, what, name, obj, options, lines):
    """Read the #: comments where the two re-exported tuples are defined."""
    from sphinx.pycode import ModuleAnalyzer

    modules = {"FLOWS": "inverse", "MODEL_PORTFOLIO_COLUMNS": "model_portfolio"}
    symbol = name.rsplit(".", 1)[-1]
    if what == "data" and symbol in modules:
        module = f"vol_trading_strats.backtest.{modules[symbol]}"
        lines[:] = ModuleAnalyzer.for_module(module).find_attr_docs()["", symbol]


def setup(app):
    app.connect("autodoc-process-docstring", _tuple_docs)
