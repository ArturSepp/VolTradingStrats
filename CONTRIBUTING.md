# Contributing

*Author [Artur Sepp](https://github.com/ArturSepp) · [Repository guide](README.md) · [CITATION.cff](CITATION.cff)*

Keep changes local while review is pending. Include the smallest deterministic test that reproduces a change. Separate contract selection from execution and retain cash-flow checks. Use simulated data and preserve contributor notices.

With an external Python 3.12 environment, install the locked test group and docs extra, then run `python -m pytest -q`. Review changes to numerical baselines independently.
