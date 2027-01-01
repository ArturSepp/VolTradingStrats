# vol-trading-strats

*Author: [Artur Sepp](https://github.com/ArturSepp) / First recorded: [2026-12-27](https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361)*

Implemented in [VolTradingStrats](https://github.com/ArturSepp/VolTradingStrats).
Software citation: [CITATION.cff](https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff).

**Backtesting of volatility trading strategies with options: point-in-time contract selection, delta-hedged account replay, and P&L attribution to options, hedges, costs and funding**

Write a strategy once as a dated list of option trades. Replay that list in an account with
stated sizing, settlement, hedging and cost conventions. Accounts cover USD-settled index and
equity options and coin-settled inverse options hedged with a perpetual.

**Install:** `pip install vol-trading-strats` · **Import:** `vol_trading_strats` · **Status:** Alpha

[![PyPI](https://img.shields.io/pypi/v/vol-trading-strats?style=flat-square)](https://pypi.org/project/vol-trading-strats/)
[![Python](https://img.shields.io/pypi/pyversions/vol-trading-strats?style=flat-square)](https://pypi.org/project/vol-trading-strats/)
[![CI](https://github.com/ArturSepp/VolTradingStrats/actions/workflows/required.yml/badge.svg?branch=main)](https://github.com/ArturSepp/VolTradingStrats/actions/workflows/required.yml)
[![Docs](https://readthedocs.org/projects/voltradingstrats/badge/?version=latest)](https://voltradingstrats.readthedocs.io/en/latest/)
[![License](https://img.shields.io/github/license/ArturSepp/VolTradingStrats.svg?style=flat-square)](https://github.com/ArturSepp/VolTradingStrats/blob/main/LICENSE)

**Paper:** Lucic and Sepp (2024), [Valuation and hedging of cryptocurrency inverse options](https://doi.org/10.1080/14697688.2024.2364804), *Quantitative Finance* 24(7), 851–869 · [replication code](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/README.md) · [all publications and BibTeX](https://artursepp.github.io/ArturSepp/publications/?utm_source=github&utm_medium=readme&utm_campaign=VolTradingStrats&utm_content=publications)

**Documentation:** [voltradingstrats.readthedocs.io](https://voltradingstrats.readthedocs.io/en/latest/) ·
[API](https://voltradingstrats.readthedocs.io/en/latest/api.html) ·
[input schema](https://voltradingstrats.readthedocs.io/en/latest/schema.html) ·
[accounting](https://voltradingstrats.readthedocs.io/en/latest/theory.html) ·
[limitations](https://voltradingstrats.readthedocs.io/en/latest/limitations.html)

![Top: hourly coin NAV ends at 1.015 with zero explicit fees and at 0.896, 0.805 and 0.743 with hedge fees of 1.5, 3.5 and 5 bp. Bottom: the seven signed flows at 3.5 bp. The perpetual gain of 0.174 coin exceeds the option loss of 0.160 coin. Hedge fees of 0.169 coin and option fees of 0.040 coin produce the net loss.](https://raw.githubusercontent.com/ArturSepp/VolTradingStrats/main/docs/_static/inverse_straddles_flows.png)

*Weekly short straddles on one synthetic path, hedged hourly with a perpetual. The four accounts
trade the same contracts and differ in fees only. The bars split the 3.5 bp result into the seven
signed flows of `vts.FLOWS`. See the [first highlighted example](#highlighted-examples).*

---

## Why vol-trading-strats

The return of an option strategy depends on conventions that the trading rule does not state:
how a position is sized from equity, whether premium and profit settle in dollars or in the
underlying coin, which instrument hedges the delta and how often, what each fill and each hedge
trade costs, and what funding the hedge pays. Two backtests of one rule can differ in each of
these.

The package separates the rule from the account. A selector reads point-in-time option quotes
and writes a model portfolio, a five-column log of dated `add` and `close` instructions. An
account replays that log. Hold the log fixed and change one account input to measure the effect
of that input.

### Key differentiators

- **One model log, many accounts.** The log has the columns `timestamp`, `log_type_model`,
  `trade_id`, `contract` and `allocated_size`. `vts.validate_model_portfolio` accepts a log from
  any producer, so a strategy built elsewhere replays in the same accounts. See the
  [input schema](https://voltradingstrats.readthedocs.io/en/latest/schema.html).
- **Point-in-time selection with recorded rejections.** A selector sees the quotes of the current
  observation only. A quote whose `source_time` is later than the observation cannot open a
  trade. An incomplete package is listed in `rejections` with its reason. See the
  [API](https://voltradingstrats.readthedocs.io/en/latest/api.html).
- **Coin-settled inverse options.** `vts.backtest_inverse` replays contiguous rolls on an hourly
  clock, hedges the net delta with a perpetual and settles at the index. Each hour's change in
  net asset value (NAV) splits into the seven signed flows of `vts.FLOWS`: option, entry versus
  mark, option fee, perpetual, execution, hedge fee and funding. See
  [accounting](https://voltradingstrats.readthedocs.io/en/latest/theory.html).
- **Costs are inputs.** `vts.Costs` sets the fill (mark, mid or side), a premium rate, a hedge
  rate on turnover, entry and delivery rates per underlying unit and their cap. Rates are
  decimals: `0.00035` is 3.5 basis points (bp).
- **A reconciliation check for every replay.** `ledger.check()` raises `ArithmeticError` when opening equity plus
  the seven flows differs from NAV by more than 1e-10. `account.check_accounting()` reconciles
  lots, cash, hedge flows and NAV in the general account.
- **Offline lessons.** Twelve scripts run on deterministic synthetic markets without a network.
  Lessons 5 to 12 expose a `calculate()` that returns unrounded tables. See [Examples](#examples).

### When to use it — and when not

Use it to study how hedging frequency, execution, fees, funding, sizing and settlement currency
change the result of a fixed option strategy, and to replay a model portfolio produced by
another system.

It does not price options, read exchange feeds or fit models. In the same stack, use
[`vanilla-option-pricers`](https://github.com/ArturSepp/VanillaOptionPricers) for prices and
implied volatilities, [`option-chain-analytics`](https://github.com/ArturSepp/OptionChainAnalytics)
for chain containers and data providers, [`stochvolmodels`](https://github.com/ArturSepp/StochVolModels)
for stochastic volatility models and [`qis`](https://github.com/ArturSepp/QuantInvestStrats) for
performance reporting. Order queues, market depth and broker margin are outside its scope; see
[limitations](https://voltradingstrats.readthedocs.io/en/latest/limitations.html).

- For equity option screening with entry signals, profit targets and stop-losses, see [Optopsy](https://github.com/goldspanlabs/optopsy).
- For equity portfolios with option overlays and a Rust engine, see [options_portfolio_backtester](https://github.com/lambdaclass/options_portfolio_backtester).
- For daily index and single-stock option strategies with an ORATS data pipeline, volatility forecasting and Reg T margin, see [volatility-trading](https://github.com/anthonymakarewicz/volatility-trading).
- For configurable backtest liquidation or live Deribit connectivity, see NautilusTrader's [simulated liquidation](https://nautilustrader.io/docs/rust-api-latest/nautilus_backtest/config/struct.SimulatedVenueConfigBuilder.html) and [Deribit integration](https://nautilustrader.io/docs/latest/integrations/deribit/).

## Installation

```bash
pip install vol-trading-strats
```

Upgrade with `pip install --upgrade vol-trading-strats`. The package needs Python 3.12 or
later. CI tests Python 3.12 on Linux and local verification covers Windows. It installs
`option-chain-analytics` 6.3.0 or later, `qis` 6.6.0 or later and `vanilla-option-pricers`
2.1.0 or later, with NumPy 2, pandas 2.2 or later, SciPy, Numba, Matplotlib, seaborn and PyYAML.

The wheel contains the library. The twelve lessons and the replication study come with the
source:

```bash
git clone https://github.com/ArturSepp/VolTradingStrats.git
cd VolTradingStrats
pip install .
python examples/first_success.py
```

| Extra | Installs | Use |
|---|---|---|
| `docs` | Sphinx 9.2 and Docutils 0.23.1 or later, on Python 3.13 or later | Build the documentation |

Market data is not distributed. The lessons generate their own synthetic markets. Historical
studies need inputs that you are authorised to use.

## Table of contents

1. [Why vol-trading-strats](#why-vol-trading-strats)
2. [Installation](#installation)
3. [Statement of need](#statement-of-need)
4. [Overview](#overview)
5. [Five-minute quickstart](#five-minute-quickstart)
6. [Examples](#examples)
7. [Testing](#testing)
8. [Changelog](#changelog)
9. [Feedback & contributing](#feedback-contributing)
10. [Acknowledgments](#acknowledgments)
11. [Citation](#citation)
12. [Ecosystem](#ecosystem)
13. [License](#license)
14. [Disclaimer](#disclaimer)

## Statement of need

Research on volatility strategies compares one trading rule across accounts: the same short
straddle in a dollar account and in a coin account, hedged daily or hourly, at maker or taker
fees. A backtest that fuses the rule with one account cannot make that comparison without
rewriting the rule. For coin-settled inverse options the conventions carry more of the result,
because premium, payoff, collateral and hedge profit and loss are all in the underlying coin and
the hedge pays funding. `vol-trading-strats` is a public implementation in which the rule is a
dated log and each convention is a named input with stated units, so that a result can be rerun
with one assumption changed.

| Paper | Implemented analytics | Where |
|---|---|---|
| Lucic, V. and Sepp, A. (2024), *Valuation and hedging of cryptocurrency inverse options*, [Quantitative Finance 24(7), 851–869](https://doi.org/10.1080/14697688.2024.2364804) | Hourly replay of inverse option strategies with a perpetual hedge, funding and fees. The fixed-strike deltas and one-day hedging P&L of Figures 1 and 2 run offline. The exhibit code for Figures 3–9 and Tables 1–5 reads inputs that you supply. | [`papers/crypto_options_qf_2024`](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/README.md) |

The study guide lists, exhibit by exhibit, what has been reproduced and what has not.

## Overview

| Step | Call | Result |
|---|---|---|
| 1. Observe | An OptionChainAnalytics `OptionsDataDFs` with `chain_ts` and `spot_data` | Point-in-time quotes for one underlying |
| 2. Select | A preset such as `vts.short_straddles`, or `vts.multi_leg` with explicit `vts.Leg` objects | `StrategyResults` with `opportunities`, `portfolio_options`, `rejections` and `model_portfolio` |
| 3. Replay | `vts.backtest_account_portfolio` for the general account, or `vts.inverse_orders` and `vts.backtest_inverse` for the hourly inverse ledger | `ReportData` or `Ledger` |
| 4. Check | `account.check_accounting()` or `ledger.check()` | A reconciled NAV path in the account currency |

Import the package as `vts`. Public names are the ones exported from the package root. The
status is Alpha: a public signature can change between minor versions before 1.0, and each
change is recorded in the changelog. The modules sit under `vol_trading_strats.backtest`:
selection in `multi_leg`, `presets` and `leg_selection`, the model log in `model_portfolio`, the
general account in `account`, `account_report_data`, `account_risk` and `settlement`, and the
inverse ledger in `inverse`, `execution` and `funding`.

### Analytics at a glance

| Area | What the package computes |
|---|---|
| Selection | Same-expiry option packages from `vts.Leg` selectors: at the money, an absolute delta in a band, a fixed strike, or an offset from an earlier leg. Entry and exit are set in UTC calendar days to expiry. |
| Presets | Long and short calls, puts, straddles and strangles; call and put spreads; risk reversals; butterflies; iron condors. Thirteen functions that delegate to `vts.multi_leg`. |
| Model portfolio | The five-column log `vts.MODEL_PORTFOLIO_COLUMNS` and its validation by `vts.validate_model_portfolio`. |
| General account | Replay in USD or coin (`vts.PnlAccounting`) with five sizing rules (`vts.PortfolioSizing`), three settlement policies (`vts.OptionSettlementPolicy`), no, dynamic or static delta hedging (`vts.DeltaHedging`) and an optional equity stop (`vts.AccountRiskPolicy`). `vts.ReportData` returns NAV, P&L by source, delta exposures, funding and transaction costs. |
| Inverse ledger | Hourly replay of contiguous coin-settled rolls with a perpetual hedge. `vts.Ledger` holds the `hourly`, `rolls` and `positions` tables. `vts.Funding` selects one of three funding conventions. |
| Synthetic markets | `vol_trading_strats.synthetic` generates a USD index panel and two coin-settled weekly markets. All are deterministic. |

## Five-minute quickstart

After `pip install vol-trading-strats`, run this offline example. It selects calls on a
synthetic USD index panel and replays the same instructions in two accounts.

```python
import vol_trading_strats as vts
from vol_trading_strats.synthetic import call_panel

panel = call_panel()  # synthetic USD index options, business days at 23:00 UTC

# 1. Select. When flat, buy the call nearest 0.30 delta. Close it with 30 days left.
research = vts.long_calls(
    panel,
    max_entry_dte=60,
    exit_dte=30,
    dte_interval=7,
    leg1_delta={"min": 0.20, "target": 0.30, "max": 0.40},
    min_bid_ask=0.10,
)
model = research.model_portfolio
print(f"{len(research.opportunities)} opportunities | {len(research.contracts)} calls | {len(model)} instructions")
for row in model.itertuples(index=False):
    print(f"  {row.timestamp:%Y-%m-%d %H:%M}  {row.log_type_model:5s}  {row.trade_id}  {row.contract}  {row.allocated_size:+.1f}")

# 2. Replay the same instructions in two USD accounts that differ in size only.
for trade_level in (10_000.0, 20_000.0):
    account = vts.backtest_account_portfolio(
        panel,
        model_portfolio=model,
        account_specs=vts.AccountSpecs(
            initial_deposit_usd=100_000.0,
            trade_level_usd=trade_level,
            portfolio_sizing=vts.PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
            delta_hedging=vts.DeltaHedging.NONE,
        ),
        settlement_policy=vts.OptionSettlementPolicy.US_INDEX_OPTION_MARK,
        account_portfolio_event_freq="B",
        hour_offset=23,
    )
    account.check_accounting()
    print(f"Trade level USD {trade_level:,.0f} | ending NAV USD {account.account_ledger.nav.iloc[-1]:,.2f}")
```

```text
98 opportunities | 3 calls | 6 instructions
  2024-01-03 23:00  add    LC1  DEMO-20240301-C-106  +1.0
  2024-01-31 23:00  close  LC1  DEMO-20240301-C-106  +1.0
  2024-01-31 23:00  add    LC2  DEMO-20240329-C-106  +1.0
  2024-02-28 23:00  close  LC2  DEMO-20240329-C-106  +1.0
  2024-02-28 23:00  add    LC3  DEMO-20240412-C-104  +1.0
  2024-03-13 23:00  close  LC3  DEMO-20240412-C-104  +1.0
Trade level USD 10,000 | ending NAV USD 99,862.25
Trade level USD 20,000 | ending NAV USD 99,724.50
```

The selector found 98 overlapping opportunities and traded three calls. A close repeats the lot
identifier and the signed allocation of its opening. Both accounts start at USD 100,000 and hold
no hedge. Doubling the constant trade level doubles the dollar profit and loss along this path.
The decisions did not change; the account did.
[Lesson 1](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/first_success.py)
and [lesson 3](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/replay_portfolio.py)
expand the two steps.

## Examples

### Highlighted examples

**A weekly inverse straddle hedged hourly.** Each Friday at 08:00 UTC the account sells a
one-week at-the-money (ATM) put and call on a coin-settled market, hedges the net delta hourly with a
perpetual and settles at the next Friday's index. It starts with one coin on 5 January 2024.
The first week seeds the account and 59 rolls follow through 28 February 2025. The market is one
synthetic path with seed 0 and 55% implied volatility. Annualised realised volatility over all
10,080 hourly log returns is 54.8790%. The four replays trade the same contracts and differ in
fees only. The figure at the top of this page shows the four NAV paths and the seven flows at
3.5 bp.

```python
from option_chain_analytics import OptionsDataDFs
import vol_trading_strats as vts
from vol_trading_strats.synthetic import inverse_random_panel

market = inverse_random_panel(weeks=60, implied_vol=0.55, seed=0)
clock = market.spot_data.index[::168]  # Fridays at 08:00 UTC
weekly = OptionsDataDFs(
    chain_ts=market.chain_ts.loc[market.chain_ts.exchange_time.isin(clock)],
    spot_data=market.spot_data.loc[clock],
    ticker="SIM",
)
strategy = vts.short_straddles(
    weekly,
    max_entry_dte=7,
    exit_dte=0,
)
orders, weights = vts.inverse_orders(weekly, strategy.model_portfolio)
print(f"{len(orders)} rolls | first trade {orders.entry.iloc[0]:%Y-%m-%d %H:%M} UTC")

books = {}
rates = {"Zero explicit fees": 0.0, "1.5 bp": 0.00015, "3.5 bp": 0.00035, "5 bp": 0.00050}
for label, rate in rates.items():
    costs = vts.Costs(
        fill=vts.Price.MARK,
        fee_base=vts.Price.MID,
        premium_rate=0.0,
        hedge_rate=rate,
        underlying_rate=0.0003 if rate else 0.0,
        delivery_rate=0.00015 if rate else 0.0,
        premium_cap=0.125 if rate else None,
    )
    ledger = vts.backtest_inverse(
        market,
        orders,
        books={"Short Straddle": weights},
        costs=costs,
        funding=vts.Funding.TARGET,
        usd=False,
        liquidate=True,
    )
    ledger.check()
    books[label] = ledger.hourly.xs("Short Straddle", level=1, axis=1)

print("Cumulative flows in coin | 3.5 bp")
for flow in vts.FLOWS:
    print(f"  {flow:18s} {books['3.5 bp'][flow].sum():+z.9f}")
print("Ending NAV in coin | initial NAV 1")
for label, hourly in books.items():
    print(f"  {label:18s} {hourly.nav.iloc[-1]:.9f}")
```

```text
59 rolls | first trade 2024-01-12 08:00 UTC
Cumulative flows in coin | 3.5 bp
  option             -0.159809555
  entry_vs_mark      +0.000000000
  option_fee         -0.039579759
  perp               +0.174011365
  execution          +0.000000000
  hedge_fee          -0.168796027
  funding            -0.000755043
Ending NAV in coin | initial NAV 1
  Zero explicit fees 1.015159528
  1.5 bp             0.896354814
  3.5 bp             0.805070980
  5 bp               0.742635935
```

Selection runs on the weekly clock and the replay on the hourly clock. At 3.5 bp the seven
flows reduce NAV by 0.194929020 coin, of which hedge fees are 0.168796027 coin. The case with
zero explicit fees keeps hedge execution and funding. Each paid case fills options at mark and
charges 3 bp at entry and 1.5 bp on in-the-money delivery, capped at 12.5% of the midpoint
premium at entry and of the intrinsic value at expiry. Only the perpetual hedge fee varies
between the paid cases. The
[fee schedule](https://support.deribit.com/hc/en-us/articles/25944746248989-Fees) was reviewed
on 26 December 2026. The midpoint cap base and the 5 bp rate are modelling assumptions. The
scenarios simulate neither order routing nor attainable fills.

**Three hedged strategies on the same path.**
[Lesson 8](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/convexity_risk_premium.py)
replays a short straddle, a risk reversal and a four-leg volatility butterfly over the same 59
weeks from one initial coin, at flat 55% implied volatility, with hourly hedges and a 3.5 bp
perpetual fee. Positions are signed contracts per opening coin.

| Strategy | Put wing | ATM put | ATM call | Call wing | Net coin return |
| --- | ---: | ---: | ---: | ---: | ---: |
| Short straddle | 0 | −1 | −1 | 0 | −19.493% |
| Risk reversal | −1 | 0 | 0 | +1 | −15.202% |
| Volatility butterfly | +1 | −1 | −1 | +1 | −14.234% |

Each account sizes its next trade from its own NAV. The risk exposures differ, so these returns
cannot rank the strategies at equal risk.

### Runnable examples

Run each script from the source root, for example `python examples/inverse_straddles.py`.
Lessons 6 to 8 need
[`_risk_premium.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/_risk_premium.py)
beside the script. The
[example guide](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/README.md)
gives the conventions, the worked numbers and the optional use of your own observations.

| # | Question | Script |
|---:|---|---|
| 1 | Which calls does a delta band select, and which instructions follow? | [`first_success.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/first_success.py) |
| 2 | How do linked and independent strikes form one package? | [`multi_leg.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/multi_leg.py) |
| 3 | How do the same decisions replay at two trade levels and under two hedging policies? | [`replay_portfolio.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/replay_portfolio.py) |
| 4 | What do mark, mid and side fills cost on the same trades? | [`execution_sensitivity.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/execution_sensitivity.py) |
| 5 | How do fees, hedge execution and funding move the NAV of a weekly short straddle? | [`inverse_straddles.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/inverse_straddles.py) |
| 6 | Why can a positive spread of implied over realised volatility lose money? | [`volatility_risk_premium.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/volatility_risk_premium.py) |
| 7 | What does a risk reversal cost, and what does it return after hedging? | [`skew_risk_premium.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/skew_risk_premium.py) |
| 8 | What does it cost to buy both wings against the at-the-money pair? | [`convexity_risk_premium.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/convexity_risk_premium.py) |
| 9 | How much does each account sell after a loss? | [`account_sizing.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/account_sizing.py) |
| 10 | What does a delta hedge offset, and what remains? | [`delta_hedge.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/delta_hedge.py) |
| 11 | Which lots close, stay open and enter on a Friday roll? | [`portfolio_rolls.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/portfolio_rolls.py) |
| 12 | How does perpetual funding compare with the basis of dated futures? | [`perp_vs_futures.py`](https://github.com/ArturSepp/VolTradingStrats/blob/main/examples/perp_vs_futures.py) |

### From method to implementation

The commands run from the source root. The
[exhibit guide](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/replication/EXHIBITS.md)
gives the fields, clocks and currency conventions of each exhibit of Lucic and Sepp (2024).

| Exhibit | Command | Inputs |
|---|---|---|
| Figure 1, fixed-strike deltas | `python -m papers.crypto_options_qf_2024.replication.run --exhibit figure-1 --output OUT` | None |
| Figure 2, one-day hedging P&L | `python -m papers.crypto_options_qf_2024.replication.run --exhibit figure-2 --output OUT` | None |
| Synthetic study, 60 rolls over 10,081 hours | `python -m papers.crypto_options_qf_2024.replication.run --fixture --output OUT` | Generated |
| Figures 3–9 and Tables 1–5 | The same runner with `--inputs` and a local copy of `market.json` | Your own authorised data |

## Testing

```bash
uv sync --locked --python 3.12.14 --group test
python -B -m pytest -q -m "not local_data"
python -B -m pytest -q -m "not local_data" papers/crypto_options_qf_2024/replication/tests
uvx --from ruff==0.16.2 ruff check src tests examples papers tools .github
```

Both test selections run offline on generated data. Tests marked `local_data` are reserved for
licensed inputs and are deselected. `python` is the interpreter of the synced environment.
[CONTRIBUTING.md](https://github.com/ArturSepp/VolTradingStrats/blob/main/CONTRIBUTING.md)
has the documentation build.

## Changelog

Release history is maintained in [CHANGELOG.md](https://github.com/ArturSepp/VolTradingStrats/blob/main/CHANGELOG.md).

## Feedback & contributing <a name="feedback-contributing"></a>

- **Bug:** [report a reproducible bug](https://github.com/ArturSepp/VolTradingStrats/issues/new?template=bug_report.md) with the package version or commit, the Python version, the operating system and the smallest synthetic reproduction.
- **Feature:** [request a feature](https://github.com/ArturSepp/VolTradingStrats/issues/new?template=feature_request.md) and name the strategy, account convention or input field that is missing.
- **Question or methodology:** search or open an [issue](https://github.com/ArturSepp/VolTradingStrats/issues). For a numerical question give the quote and settlement conventions, the account currency, the clock and the independent value you compared with.
- **Contribution:** read [CONTRIBUTING.md](https://github.com/ArturSepp/VolTradingStrats/blob/main/CONTRIBUTING.md) for the scope, pull requests and checks. Report a vulnerability as [SECURITY.md](https://github.com/ArturSepp/VolTradingStrats/blob/main/SECURITY.md) describes.

## Acknowledgments

ProsperoThePrince contributed to the research and to the development of the package, including
earlier versions of the strategy configuration.

## Citation

Machine-readable citation metadata is in
[`CITATION.cff`](https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff). Cite the
software, and cite the paper where you use the inverse option methods.

```bibtex
@software{sepp2026voltradingstrats,
  title={vol-trading-strats: Backtesting of volatility trading strategies with options},
  author={Sepp, Artur},
  year={2026},
  version={0.4.0},
  url={https://github.com/ArturSepp/VolTradingStrats}
}

@article{lucicsepp2024,
  author={Lucic, Vladimir and Sepp, Artur},
  title={Valuation and hedging of cryptocurrency inverse options},
  journal={Quantitative Finance},
  year={2024},
  volume={24},
  number={7},
  pages={851--869},
  doi={10.1080/14697688.2024.2364804},
  url={https://www.tandfonline.com/doi/full/10.1080/14697688.2024.2364804}
}
```

## Ecosystem

This package is part of an open-source Python stack for quantitative finance. The
[ArturSepp profile](https://github.com/ArturSepp) is the canonical catalogue:

| Package | Purpose |
|---|---|
| [`qis`](https://github.com/ArturSepp/QuantInvestStrats) | Performance analytics, backtesting, and factsheet reporting |
| [`optimalportfolios`](https://github.com/ArturSepp/OptimalPortfolios) | Portfolio construction and rolling backtesting |
| [`factorlasso`](https://github.com/ArturSepp/factorlasso) | Sparse factor-model estimation |
| [`bbg-fetch`](https://github.com/ArturSepp/BloombergFetch) | Bloomberg data in pandas DataFrames |
| [`option-chain-analytics`](https://github.com/ArturSepp/OptionChainAnalytics) | Point-in-time option-chain data and queries |
| [`vanilla-option-pricers`](https://github.com/ArturSepp/VanillaOptionPricers) | Numba-vectorised BSM and Bachelier pricing |
| [`stochvolmodels`](https://github.com/ArturSepp/StochVolModels) | Stochastic-volatility pricing and calibration |
| [`trendfollowing`](https://github.com/ArturSepp/TrendFollowingSystems) | Closed-form trend-following analytics |
| [`privateassets`](https://github.com/ArturSepp/privateassets) | Multi-factor PME for private assets |
| [`goal-based-allocation`](https://github.com/ArturSepp/GoalBasedAllocation) | Goal-based allocation under regime-switching jump-diffusions |
| [`vol-trading-strats`](https://github.com/ArturSepp/VolTradingStrats) *(this package)* | Option strategy backtests with delta hedging and P&L attribution |

`vol-trading-strats` depends on `option-chain-analytics` for chain containers and simulated
chains, on `qis` for time-series utilities and on `vanilla-option-pricers` for vanilla prices.
No other package in the stack depends on it.

## License

The software is released under the
[MIT License](https://github.com/ArturSepp/VolTradingStrats/blob/main/LICENSE).
[NOTICE](https://github.com/ArturSepp/VolTradingStrats/blob/main/NOTICE) records the
attribution. The licence covers the original software. It does not cover the manuscript, its
LaTeX source and its figures under `papers/crypto_options_qf_2024/paper/`, which remain the
authors' work, and it grants no rights to market data.

## Disclaimer

`vol-trading-strats` is distributed FREE & WITHOUT ANY WARRANTY under the MIT License. See
[LICENSE](https://github.com/ArturSepp/VolTradingStrats/blob/main/LICENSE) in the release for
details. Use the routes in [Feedback & contributing](#feedback-contributing) for bugs, feature
requests and methodology questions. The synthetic examples illustrate conventions. They provide
no empirical investment evidence, and nothing in this repository is investment advice.
