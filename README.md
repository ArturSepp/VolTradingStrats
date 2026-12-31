# VolTradingStrats

*Author: [Artur Sepp](https://github.com/ArturSepp) / First recorded: [2026-12-27](https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361)*

Implemented in [VolTradingStrats](https://github.com/ArturSepp/VolTradingStrats).
Software citation: [CITATION.cff](https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff).

**GitHub source preview for Python 3.12.** Install from this repository. The `+private` version suffix marks a local build that cannot be uploaded to PyPI. Read the [source guide](docs/index.rst).

VolTradingStrats is a Python library for constructing, backtesting and analysing volatility trading strategies with options. Build option portfolios, simulate delta hedging and execution, and attribute profit and loss to option positions, hedges, transaction costs and funding.

Start with a weekly inverse straddle hedged hourly with a perpetual. Keep the contracts fixed across scenarios and trace the effect of fees, hedge execution and funding on NAV.

Inverse replay requires contiguous rolls, one expiry per roll and stable signed leg weights. The hourly market contains inverse option premiums in coin, an index and a perpetual hedge. The general account uses its own quote and settlement conventions and a five-column model log. Its columns are `timestamp`, `log_type_model`, `trade_id`, `contract`, `allocated_size`.

## Replay a weekly inverse straddle

In an external Python 3.12 environment, install from GitHub with `python -m pip install "git+https://github.com/ArturSepp/VolTradingStrats"` or run `python -m pip install .` from the source root. Run `python examples/inverse_straddles.py` or copy the example below. Each block runs independently from this directory. The wheel contains the library. The source includes twelve tutorials and the [Lucic and Sepp (2024) inverse options study](papers/crypto_options_qf_2024/README.md). Run two model figures and a synthetic hedge offline. Historical exhibits require your own authorised inputs.

Start at one coin on 5 January 2024 at 08:00 UTC. Select contracts on Fridays and replay them hourly through 28 February 2025 at 08:00 UTC. The first week seeds the account. Annualised realised volatility is 54.8790% over all 10,080 hourly log returns, against 55% implied.

![Hourly coin NAV falls furthest at a 5 bp hedge fee, followed by 3.5 bp and 1.5 bp.](docs/_static/inverse_straddles.png)

One synthetic path, seed 0. Each paid case fills options at mark and charges 3 basis points (bp) at entry and 1.5 bp on in-the-money delivery. The 12.5% caps use midpoint premium at entry and intrinsic value at expiry. Only the perpetual hedge fee varies. Regenerate with [`python -m tools.figures`](tools/figures.py) using [lesson 5](examples/inverse_straddles.py).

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

At 3.5 bp, the seven signed flows reduce net asset value (NAV) by 0.194929020 coin. Hedge fees account for 0.168796027 coin of that debit. Execution rounds to zero in aggregate even though individual trades cross from mark to last. The zero-explicit-fee case retains execution and funding. Compare the three paid paths to isolate the hedge rate. Each account resizes at its own NAV.

The [fee schedule](https://support.deribit.com/hc/en-us/articles/25944746248989-Fees) was reviewed on 26 December 2026. The midpoint cap base and the 5 bp study rate are modelling assumptions. These scenarios simulate neither order routing nor attainable fills.

## Why did a positive volatility spread lose money?

[Lesson 6](examples/volatility_risk_premium.py) follows each Friday straddle to the next Friday at 08:00 UTC. In 26 of 59 simulated weeks, annualised at-the-money implied volatility (IV) exceeded subsequent realised volatility. At a 3.5 bp perpetual fee, 17 of those 26 trades lost coin.

From 3 to 10 May 2024, entry IV was 55.000% and realised volatility was 54.409%, a spread of +0.591 volatility points. The options earned 0.050936 coin while the hourly hedge lost 0.052766 coin. After execution, fees and funding the account lost 0.7074% of opening coin NAV. Run `python examples/volatility_risk_premium.py` to reconcile the seven flows. The spread uses information available only at expiry. One path cannot estimate an expected premium.

## What does a four-point risk reversal cost?

[Lesson 7](examples/skew_risk_premium.py) buys a call and sells a put, targeting 0.25 absolute delta on each wing. On 12 January 2024 at 08:00 UTC, raising the annual call IV to 57% and lowering the put IV to 53% gave a +4 volatility point risk reversal. The one-week pair cost 0.0035121 coin, up from 0.0017346 coin at flat 55% IV.

With hourly hedges and a 3.5 bp perpetual fee, the long trade lost 23.40% in coin across 59 simulated weeks with richer calls. It lost 15.20% on the same path with flat IV. Run `python examples/skew_risk_premium.py` to reverse the trade or compare richer puts. The separate chain example shows how the minimum tenor affects the quoted maturity.

## What does it cost to buy both wings?

[Lesson 8](examples/convexity_risk_premium.py) buys a 25-delta put and call and sells the ATM put and call at a common strike. On 12 January 2024 at 08:00 UTC, the four options together paid an opening credit of 0.0373161 coin at flat 55% IV. Raising both wing IVs to 57% reduced the credit to 0.0355241 coin. The butterfly quote rose by two volatility points while the risk reversal stayed at zero.

Run `python examples/convexity_risk_premium.py` to see the four fee cases. The short straddle, risk reversal and volatility butterfly use the same 59 simulated weeks and one initial coin in the comparison below. Positions are signed contracts per opening coin. All three use flat 55% IV, hourly hedges and a 3.5 bp perpetual fee.

| Strategy | Put wing | ATM put | ATM call | Call wing | Net coin return |
| --- | ---: | ---: | ---: | ---: | ---: |
| Short straddle | 0 | −1 | −1 | 0 | −19.493% |
| Risk reversal | −1 | 0 | 0 | +1 | −15.202% |
| Volatility butterfly | +1 | −1 | −1 | +1 | −14.234% |

Each account sizes its next trade from its own NAV. Risk exposures differ, so these returns cannot rank the strategies on equal risk.

## Strategy guide

Exposures can overlap. A volatility position may also carry skew and directional risk.

| Question | Position and interpretation |
| --- | --- |
| How does hedged profit and loss vary with the index path and costs? | [`vts.short_straddles`](examples/inverse_straddles.py) sells one put and one call at the same strike. Use the hourly replay to study volatility exposure after hedging. |
| How do the wings compare? | [`vts.risk_reversals`](docs/api.rst#strategy-presets) buys a 25-delta call and sells a 25-delta put by default. Relative wing prices reflect skew. The position retains directional exposure. |
| How does the payoff bend around the centre? | [`vts.butterflies`](docs/api.rst#strategy-presets) defaults to equally spaced calls with weights +1, −2, +1. Before premiums, the piecewise linear payoff rises to the middle strike and falls to zero at the upper wing. The Quantitative Finance (QF) volatility butterfly has four legs. |

## The same decisions under two accounts

[Lesson 3](examples/replay_portfolio.py) supplies six dated instructions independently of the selector. Both accounts trade the same three synthetic index calls at 23:00 UTC on business days, close at observed marks and hold no hedge. Each close repeats the lot ID and signed allocation.

```python
import vol_trading_strats as vts
from examples.replay_portfolio import independent_calls, replay
from vol_trading_strats.synthetic import call_panel

market = call_panel()
model = independent_calls()
assert list(model.columns) == list(vts.MODEL_PORTFOLIO_COLUMNS)
for size in (10_000.0, 20_000.0):
    account = replay(
        market,
        model,
        policy=vts.OptionSettlementPolicy.US_INDEX_OPTION_MARK,
        deposit=100_000.0,
        size=size,
    )
    account.check_accounting()
    print(f"Trade level USD {size:,.0f} | ending NAV USD {account.account_ledger.nav.iloc[-1]:,.2f}")
```

The accounts finish at USD 99,862.25 and USD 99,724.50. Doubling the constant trade level doubles dollar profit and loss along this path.

## How much does each account sell after a loss?

Run `python examples/account_sizing.py` for [lesson 9](examples/account_sizing.py).
The simulation sells unhedged weekly BTC straddles at mark, paying 0.5% of
entry premium. On 12 January 2024 at 08:00 UTC spot reached USD 120.
With the same −0.5 allocation per leg, a fixed USD 100 budget sold
0.416667 BTC per leg. Sizing from the remaining USD balance sold 0.388739 BTC.
The [example guide](examples/README.md#why-do-the-lot-sizes-differ)
compares both coin accounts and describes the optional observed OCA inputs.

## What does a delta hedge offset?

Run `python examples/delta_hedge.py` for [lesson 10](examples/delta_hedge.py).
In the hour ending 05:00 UTC on 12 January 2024, the simulated long call
gained 0.0146566 BTC and the short perpetual lost 0.0092385 BTC before
funding and fees. The [hourly calculation](examples/README.md#what-does-the-hedge-offset)
uses the hedge held during the move. Reverse the position on the same path
to see which flows change sign and which charges remain.

## Which lots roll on Friday?

Run `python examples/portfolio_rolls.py` for [lesson 11](examples/portfolio_rolls.py).
At 08:00 UTC on 19 January 2024 the simulated account closes one lot in
the 26 January BTC put, keeps a second lot in the same put and opens a
third. Follow each trade ID in the [roll schedule](examples/README.md#which-lots-stay-open)
to see how a 25% weekly allocation becomes a short position of 0.125 BTC
per leg across four expiries.

## What does a long hedge cost?

Run `python examples/perp_vs_futures.py` for [lesson 12](examples/perp_vs_futures.py).
At 00:00 UTC on 9 January 2024 the simulated long BTC perpetual had paid
funding at a 4.2437% annualised rate over the previous day. The nearest
future then quoted a 6% annualised premium with 80 hours left. The
[seven-day comparison](examples/README.md#which-hedge-carries-the-cost)
shows the next contract at expiry and explains why these rates alone
cannot tell you which hedge would have earned more.

## Build a model portfolio

A preset and its explicit leg give the same log. Select the call closest to 0.30 delta in the specified band. [Lesson 2](examples/multi_leg.py) extends this construction to linked strikes.

```python
import vol_trading_strats as vts
from vol_trading_strats.synthetic import call_panel

panel = call_panel()
band = {"min": 0.20, "target": 0.30, "max": 0.40}
calls = vts.long_calls(
    panel,
    max_entry_dte=60,
    exit_dte=30,
    dte_interval=7,
    leg1_delta=band,
    min_bid_ask=0.10,
)
explicit = vts.multi_leg(
    panel,
    legs=[vts.Leg("C", 1, delta=band)],
    max_entry_dte=60,
    exit_dte=30,
    dte_interval=7,
    min_bid_ask=0.10,
)
assert calls.model_portfolio.equals(explicit.model_portfolio)
print(len(calls.opportunities), len(calls.portfolio_options), len(calls.model_portfolio))
```

[Lesson 1](examples/first_success.py) gives 98 overlapping opportunities, three selected calls and six instructions. Only the dated model decisions enter account replay. Future exit values belong to the research results.

## When to use something else

- For equity option screening with entry signals, profit targets and stop-losses, see [Optopsy](https://github.com/goldspanlabs/optopsy).
- For equity portfolios with option overlays and a Rust engine, see [options_portfolio_backtester](https://github.com/lambdaclass/options_portfolio_backtester).
- For configurable backtest liquidation or live Deribit connectivity, see NautilusTrader’s [simulated liquidation](https://nautilustrader.io/docs/rust-api-latest/nautilus_backtest/config/struct.SimulatedVenueConfigBuilder.html) and [Deribit integration](https://nautilustrader.io/docs/latest/integrations/deribit/).

## Further reading

[Examples](examples/README.md) · [API](docs/api.rst) · [Input schema](docs/schema.rst) · [Accounting](docs/theory.rst) · [Inverse options replication](docs/qf.rst) · [Limitations](docs/limitations.rst)

The synthetic examples illustrate conventions. They provide no empirical investment evidence.

## Acknowledgements

We thank ProsperoThePrince for contributing to the research and helping develop the package.
