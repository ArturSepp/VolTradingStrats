# Contributing

*Author: [Artur Sepp](https://github.com/ArturSepp) / First recorded: [2026-12-27](https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361)*

Implemented in [VolTradingStrats](https://github.com/ArturSepp/VolTradingStrats).
Software citation: [CITATION.cff](https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff).

## Scope

VolTradingStrats builds option portfolios from prepared OptionChainAnalytics observations
and replays accounts. Keep contract selection separate from execution and preserve cash-flow
checks. Direct pricing and implied volatility work to `vanilla-option-pricers`, chain
containers and feed readers to `option-chain-analytics`, and general time-series analytics
and plots to `qis`.

## Issues

Search existing issues first. Use the [bug report](.github/ISSUE_TEMPLATE/bug_report.md)
or [feature request](.github/ISSUE_TEMPLATE/feature_request.md) form. Give the commit,
Python version, operating system and smallest synthetic reproduction.

For a numerical discrepancy, include the quote and settlement conventions, account currency,
observation and execution clock, and the independent value you compared against. Never
attach licensed data, credentials or personal paths. Report vulnerabilities privately
as described in [SECURITY.md](SECURITY.md).

## Pull requests

Fork the repository and create one branch per topic. Use the pull request form to explain
the change and include the smallest deterministic test that exercises it. Preserve
contributor notices.

- Give an independent reference for a changed numerical baseline.
- Record public signature changes in [CHANGELOG.md](CHANGELOG.md).
- Discuss a new runtime dependency in an issue before proposing it in code.

The maintainer reviews pull requests. The `VolTradingStrats required` check must pass
before merge.

## Checks

The following commands use the CI shell. Set `RUNNER_TEMP` to an existing scratch directory
and select the corresponding environment for each profile so that `python` resolves there.

Run the locked Python 3.12 profile, lint and both offline test selections.

```sh
uv sync --locked --python 3.12.14 --group test
uvx --from ruff==0.16.2 ruff check src tests examples papers tools .github
python -B -m pytest -q -m "not local_data" --junitxml="$RUNNER_TEMP/results.xml"
python -B -m pytest -q -m "not local_data" papers/crypto_options_qf_2024/replication/tests --junitxml="$RUNNER_TEMP/paper.xml"
```

Build the guide with the locked Python 3.13 profile and verify local links.

```sh
uv sync --locked --python 3.13 --extra docs
python -B -m sphinx -E -W --keep-going -b html -d "$RUNNER_TEMP/doctrees" docs "$RUNNER_TEMP/html"
python -B .github/contracts.py links "$RUNNER_TEMP/html"
```
