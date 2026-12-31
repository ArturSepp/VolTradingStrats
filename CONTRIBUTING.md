# Contributing

*Author: [Artur Sepp](https://github.com/ArturSepp) / First recorded: [2026-12-27](https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361)*

Implemented in [VolTradingStrats](https://github.com/ArturSepp/VolTradingStrats).
Software citation: [CITATION.cff](https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff).

Keep changes local while review is pending. Include the smallest deterministic test that reproduces a change. Separate contract selection from execution and retain cash-flow checks. Use simulated data and preserve contributor notices.

In an external Python 3.12 environment, install the locked test group and run `python -m pytest -q`. Review changes to numerical baselines independently.

Build the documentation in a separate Python 3.13 environment with `uv sync --locked --python 3.13 --extra docs`. Run `python -m sphinx -E -W -b html docs <output-dir>` with that environment's interpreter.
