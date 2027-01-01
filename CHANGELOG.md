# Changelog

This file records public changes to VolTradingStrats.

## [Unreleased]

- Changed the inverse options study guide and the `inverse_chart` illustration of hedge fees and cash flows.

## [0.4.0] - 2026-12-31

This is the first release on PyPI. Install with `python -m pip install vol-trading-strats`.
If you use the GitHub source preview, replace `AccountSpecs.acount_id` with
`AccountSpecs.account_id`, including the constructor keyword.

### Added

- Build a five-column model portfolio and replay its instructions in separate accounts.
- Select multiple legs with strategy presets and optional equity stops. Selection
  checks that a supplied `source_time` is time-zone-aware and no later than the quote.
- Hold through expiry with `exit_dte=0`. The selector records the first session at
  or after expiry and leaves settlement valuation to the account.
- Convert whole-lot instructions into dated orders and signed weights with
  `inverse_orders`. Explicit closes coincide with expiry. The last roll can stay open.
- Replay hourly inverse hedges with `backtest_inverse` and inspect `vts.Ledger`
  and the signed flows in `vts.FLOWS`.
- Set `Costs.underlying_rate` at entry and `Costs.delivery_rate` on positive
  intrinsic at expiry. Both default to zero. `premium_cap` defaults to `None` and
  caps these charges separately. The proportional premium charge remains uncapped.
- Run the deterministic examples and compare four fee cases on a seeded
  `inverse_random_panel` in [lesson 5](examples/inverse_straddles.py).
- Compare implied and realised volatility, skew and convexity on synthetic weekly
  markets in [lesson 6](examples/volatility_risk_premium.py),
  [lesson 7](examples/skew_risk_premium.py) and [lesson 8](examples/convexity_risk_premium.py).
- Compare fixed and NAV sizing in coin and USD in [lesson 9](examples/account_sizing.py).
- Trace hourly delta hedging and funding for long and short calls in
  [lesson 10](examples/delta_hedge.py).
- Follow overlapping straddles through weekly rolls in [lesson 11](examples/portfolio_rolls.py).
- Compare hourly funding and dated futures basis in [lesson 12](examples/perp_vs_futures.py).
- Build the reference for all 36 public exports. Documentation uses Python 3.13,
  Sphinx 9.2 and Docutils 0.23.1 or later.

### Changed since the GitHub source preview

- `AccountSpecs.account_id` replaces `acount_id` without an alias.
- ATM selection uses `forward_price` first and `underlying_price` next, before
  index or spot. The selected strike can change.
- Reinvested-coin accounts report timestamped USD NAV in volatility and risk views.
  Option attribution includes realised gains and losses transferred to coin.
  Only total USD NAV includes the spot move on the original deposit.
- Minimum versions are OptionChainAnalytics 6.3.0 and QIS 6.6.0. QIS centres
  exponentially weighted variance on the current weighted mean. This changes
  reported USD NAV volatility. The optional hedge limit uses uncentred returns.
- The [2024 inverse options study](papers/crypto_options_qf_2024/README.md)
  replaces the synthetic-only study. Use `papers.crypto_options_qf_2024.replication.run`
  in place of `papers.inverse_options_qf_2023.replication.run`. Figures 1 and 2 run
  offline. Other exhibits need prepared local inputs.
