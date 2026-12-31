# Changelog

## Unreleased · 0.4.0.dev1+private

[Lesson 12](examples/perp_vs_futures.py) compares completed hourly
perpetual funding with dated futures basis across an expiry. It runs
offline with simulated prices or saved BTC or ETH responses from OCA.

[Lesson 11](examples/portfolio_rolls.py) follows overlapping short
straddles through weekly rolls. Compare signed lots and account fills
on the offline BTC example or supply prepared BTC or ETH observations.

[Lesson 10](examples/delta_hedge.py) traces hourly option P&L, perpetual
hedging, funding and fees for long and short inverse calls. It runs offline
and accepts a named call from prepared OCA observations.

[Lesson 9](examples/account_sizing.py) compares fixed and NAV sizing in
coin and USD for identical weekly short straddles. It runs offline and
accepts prepared OCA observations with current entry and expiry marks.

Reinvested-coin accounts now report USD NAV on timestamped data, including
the volatility and risk views. Option attribution includes realised gains and
losses transferred to the coin holding. Only total USD NAV includes the spot
move on the original deposit.

The API reference now builds from the documentation for all 36 public exports,
including the portfolio selectors, account replay and inverse ledger. A test checks
the reference directives and docstrings against the public API. The contributing
and security guides explain how to propose changes and report vulnerabilities.

The preview accepts Python 3.12 or later. CI runs the library tests on Python 3.12.
Documentation builds now use Python 3.13 and Sphinx 9.2 with Docutils 0.23.1
or later to fix TeX injection and cross-site scripting in generated output.

The inverse replay now exposes `vts.FLOWS` and `vts.Ledger` at the package root.

[Lesson 8](examples/convexity_risk_premium.py) prices a four-leg volatility
butterfly at flat IV and with richer wings. It reconciles the combined
hedge and compares the three weekly strategies on the same simulated path.

[Lesson 7](examples/skew_risk_premium.py) compares a quoted risk reversal
and its log-strike slope with the coin return on a hedged call and put.
It shows both trade directions on three synthetic smiles and checks two
minimum tenors on an independent OCA history.

[Lesson 6](examples/volatility_risk_premium.py) compares weekly ATM implied
and realised volatility with the signed coin flows of a hedged short straddle.
It uses the same synthetic market and fee cases as lesson 5.

The minimum versions are now OptionChainAnalytics 6.3.0 and QIS 6.6.0.
OptionChainAnalytics adds a rolling ATM volatility and skew query. QIS now
centres exponentially weighted variance on the current weighted mean. This
changes the reported volatility of USD NAV. The optional hedge limit uses
uncentred returns.

The [2024 inverse options study](papers/crypto_options_qf_2024/README.md)
replaces the synthetic-only study. In source checkouts change
`papers.inverse_options_qf_2023.replication.run` to
`papers.crypto_options_qf_2024.replication.run`. Use separate empty directories
for `--fixture` and `--reference`. Figures 1 and 2 run offline.
Other exhibits need prepared local inputs. The engine API and wheel are unchanged.

**ATM selection can change.** When `forward_price` is unavailable or invalid,
the selector now uses the dated forward in `underlying_price` before the
index or spot. Both forward fields take precedence over spot references.

**Optional inverse option fees.** `Costs` keeps its four positional arguments.
The new keyword-only fields `underlying_rate=0.0`, `delivery_rate=0.0` and
`premium_cap=None` leave existing results unchanged by default.

- Charge the underlying rate per absolute net unit at entry and the delivery
  rate on positive intrinsic at expiry. The cap limits these rates to a
  fraction of the fee-base premium and intrinsic respectively. The existing
  proportional premium charge remains uncapped.
- Convert each charge at its posting index for USD accounts. Deduct delivery
  before sizing the next roll, even when the final hedge stays open.
  A partial last roll pays no delivery.
- Positions retain entry fees only. A shared hour combines outgoing delivery
  and incoming entry in `option_fee`. Each roll includes its own charges.
- Added `inverse_random_panel` and a fifth offline tutorial. Select weekly
  short straddles on one seeded path and reconcile four fee cases against
  the same hourly market and contracts.
- The source guide now opens with the inverse ledger. All five tutorials
  run offline. The figure runner also plots hourly NAV for the paid cases.

## 0.3.0.dev1+private · Previous rehearsal

- Set `exit_dte=0` to hold through expiry. The selector records settlement
  at the first observed session at or after expiry and leaves exit values
  and mark returns missing. The account values settlement.
- Use `inverse_orders(data, model_portfolio)` to turn whole-lot instructions
  into dated rolls and signed leg weights for `backtest_inverse`. Explicit
  closes must coincide with expiry. A final roll can remain open.
- Selection checks that `source_time`, when supplied, is time-zone-aware
  and no later than the observation.

**Breaking change.** The distribution is now `vol-trading-strats`. Replace
`import sigma_strats as ss` with `import vol_trading_strats as vts` and update
references to the local alias. The old import has been removed. The rename
itself preserved the existing symbols, defaults and calculations.

The package now requires OptionChainAnalytics 6.2.0 or later. This
development build declares the MIT licence for the original software
and includes the licence and attribution notices in both archives.

## 0.2.0.dev5+private · Previous rehearsal

- Split model construction and account replay with a five-column event interface.
- Added multi-leg selection, option strategy presets and optional equity stops.
- Included four deterministic examples and a synthetic inverse-option study.
- Restricted the engineering rehearsal to Python 3.12 and the docs extra.
