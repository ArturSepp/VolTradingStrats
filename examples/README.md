# Synthetic examples

*Author: [Artur Sepp](https://github.com/ArturSepp) / First recorded: [2026-12-27](https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361)*

Implemented in [VolTradingStrats](https://github.com/ArturSepp/VolTradingStrats).
Software citation: [CITATION.cff](https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff).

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
6. [Compare entry volatility with hedged returns](volatility_risk_premium.py).
   Keep [_risk_premium.py](_risk_premium.py) beside the script. Run
   `python -B examples/volatility_risk_premium.py` from the source root.
   The same 59 trades give 26 weeks in which ATM implied volatility exceeded
   subsequent realised volatility. Of those, 5 lost coin with zero explicit fees.
   With the option charges and 1.5, 3.5 and 5 bp perpetual fees, the counts
   were 10, 17 and 20. These are counts on one simulated path.
7. [Price and hedge a risk reversal](skew_risk_premium.py).
   Keep [_risk_premium.py](_risk_premium.py) beside the script and run
   `python -B examples/skew_risk_premium.py`. Compare a long call and short put
   with the reverse trade under flat IV, richer calls and richer puts.
8. [Buy the wings and sell the ATM pair](convexity_risk_premium.py).
   Keep [_risk_premium.py](_risk_premium.py) beside the script and run
   `python -B examples/convexity_risk_premium.py`. Compare the first credit
   and hedged coin returns at flat IV and with both wings two points richer.

Run the fifth example with `python -B examples/inverse_straddles.py`. The output
shows each ending NAV and the seven signed flows at 3.5 bp. Annualised realised
volatility uses the sample standard deviation of the full path of hourly log
returns multiplied by √8,760. Seed 0 fixes one synthetic path for the locked build.

For the sixth lesson, `calculate()` returns unrounded roll and summary tables.
Each Friday 08:00 UTC observation fixes a common put and call strike. Subtract
the annualised sample volatility of the next 168 hourly returns from entry IV. A spread of 0.01 is one volatility point. The seven flows
are in coin and the simple return divides their sum by opening coin NAV.
The spread is known at expiry and cannot be used to select that trade.

Lesson 7 returns three tables from `calculate()`. The first gives OCA's
nearest wings at minimum tenors of 7 and 14 days. The other two give weekly
trades and compounded coin returns on a separate hourly market. At 08:00 UTC
each Friday VTS targets absolute delta 0.25 within [0.20, 0.30] on the next
Friday's expiry. The call IV minus put IV is the risk reversal in annual
decimals. Multiply by 100 for volatility points or divide by the log strike
ratio for the slope. A positive premium is coin paid per pair. Reversing
the legs changes the signed premium and leaves the quoted spread unchanged.

Lesson 8 returns weekly positions and flows, fee-case totals and a comparison
of lessons 6–8 from `calculate()`. Each Friday at 08:00 UTC the four legs share
the next Friday's expiry. The butterfly quote is the average wing IV less
ATM IV. Multiply this annual decimal difference by 100 for volatility points.
The signed premium is coin paid per four-leg package. A credit is negative.
The account trades the change in the combined hedge. Equal contract counts
leave different exposures to volatility across strikes.

Recreate all three illustrations with `python -m tools.figures` from the source root. The charts appear under `docs/_static/`.
