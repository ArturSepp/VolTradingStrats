# Synthetic examples

*Author [Artur Sepp](https://github.com/ArturSepp) · [Repository guide](../README.md) · [CITATION.cff](../CITATION.cff)*

Run each file from the source root after installing the library. All use deterministic OCA panels.

1. [Screen calls](first_success.py) and compare the opportunity set with actual selected contracts.
2. [Construct multi-leg packages](multi_leg.py) using linked and independent strikes.
3. [Replay an external portfolio](replay_portfolio.py) and compare trade levels and hedging policies.
4. [Compare execution](execution_sensitivity.py) with a common premium fee and alternative funding exposure.
5. [Replay weekly inverse straddles](inverse_straddles.py) under four fee scenarios.
   Select once on Fridays at 08:00 UTC, then replay 59 rolls with hourly hedging.
   All four accounts start with one coin and trade the same contracts. The
   zero-fee case retains hedge execution and funding. Compare the three paid
   cases to isolate the hedge rate.

Run the fifth example with `python -B examples/inverse_straddles.py`. The output
shows each ending NAV and the seven signed flows at 3.5 bp. Annualised realised
volatility uses the sample standard deviation of the full path of hourly log
returns multiplied by √8,760. Seed 0 fixes one synthetic path for the locked build.

Recreate all three illustrations with `python -m tools.figures` from the source root. The charts appear under `docs/_static/`.
