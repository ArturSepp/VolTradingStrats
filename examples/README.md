# Synthetic examples

*Author: [Artur Sepp](https://github.com/ArturSepp) / First recorded: [2026-12-27](https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361)*

Implemented in [VolTradingStrats](https://github.com/ArturSepp/VolTradingStrats).
Software citation: [CITATION.cff](https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff).

Run each file from the source root after installing the library. All use deterministic OCA panels. OCA is OptionChainAnalytics and VTS is VolTradingStrats.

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
9. [Size weekly straddles in coin and USD](account_sizing.py).
   Run `python -B examples/account_sizing.py`. Compare the same two short
   legs under fixed and net asset value (NAV) sizing in each currency.
10. [Trace an inverse call and its hedge](delta_hedge.py).
    Run `python -B examples/delta_hedge.py` to follow the option, perpetual,
    funding and fees through expiry. Reverse the trade on the same path.
11. [Follow overlapping straddles through a Friday roll](portfolio_rolls.py).
    Run `python -B examples/portfolio_rolls.py` to see which lots close,
    which stay open and how the account sizes each new leg.
12. [Compare perpetual funding and dated futures](perp_vs_futures.py).
    Run `python -B examples/perp_vs_futures.py` for a week of hourly
    funding and the futures available on each side of an expiry.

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

## Why do the lot sizes differ?

From the source root, run the script above or inspect the unrounded tables.

```python
from examples.account_sizing import calculate

study = calculate()
print(study.model)
print(study.lots.loc["USD_NAV_LEVEL"])
print(study.wealth.loc["USD_NAV_LEVEL"])
print(study.returns)
```

The deterministic OCA simulation seeds the account on 29 December 2023
with 1 BTC or USD 100. At 08:00 UTC on 5, 12 and 19 January 2024 it sells
one put and one call for the following Friday. Each leg has allocation
−0.5. The nearest strike to spot wins, with ties going to the lower
strike. The grid runs from USD 80 to 130 in steps of 5. This example
holds one expiry at a time. The original research ladder split exposure
across Friday expiries through one calendar month.

Annual volatility is 60% on ACT/365, with zero rates and carry. Divide each
simulated USD premium by its forward to quote coin per unit of underlying.
At expiry the simulation uses intrinsic USD value divided by that Friday's
spot. All four accounts fill at mark and pay 0.5% of absolute entry premium.
There is no hedge or funding. Each synthetic unit represents one BTC.

The first spot move from USD 100 to 120 costs the short straddle money.
On 12 January the new **absolute quantity per leg** depends on the budget.

| Budget | Calculation | BTC per leg |
| --- | --- | ---: |
| Fixed coin | 0.5 × 1 | 0.500000 |
| Coin NAV | 0.5 × pre-entry BTC balance | 0.474820 |
| Fixed USD | 0.5 × 100 / 120 | 0.416667 |
| USD NAV | 0.5 × pre-entry USD balance / 120 | 0.388739 |

Both legs use the same balance after the previous lots settle and before
either entry fee. The model stores signed fractions. The lot log records
executed underlying units, signed USD exposure and fees in the account's
currency. A close repeats the original allocation and quantity. The
`wealth` table converts the entire funded balance at each spot. This
differs from translating only trading P&L at current spot and keeping the
deposit at its starting exchange rate. Returns equal final wealth divided
by initial wealth minus one, in each currency, without annualisation.

### Optional local OCA observations

Pass an observed `DeribitHistory` packet to `calculate(history)`. Keep the
manifest and provenance beside the chain and market. This example shows
a bounded local read with a caller-supplied generation ID.

```python
import pandas as pd
import option_chain_analytics as oca
from examples.account_sizing import calculate


def compare_local(generation_id):
    if not generation_id:
        raise ValueError("Supply the saved generation ID")
    history = oca.load_local_deribit_history(
        "BTC", start=pd.Timestamp("2023-12-29 08:00", tz="UTC"),
        end=pd.Timestamp("2024-01-26 08:00", tz="UTC"), generation=generation_id,
    )
    return calculate(history)
```

OCA 6.3's standard prior-print generation reconstructs both sides and stops
before expiry. **That generation alone will raise a diagnostic.** For a
replay, supply a prepared packet with observed entry and terminal option
marks. The lesson never substitutes a delivery price or a simulated quote.
A filtered panel ranks only its supplied strikes. Mark fills are a modelling
assumption, with no claim of executable bid or ask prices.

- Give the BTC or ETH ticker, generation and `header.settings.units` in the
  manifest. Specify `price="coin"`, `index="USD"`, `forward="USD"`,
  `multiplier="forward"` and the ticker's positive `contract_size` mapping.
  OCA records 0.1 for BTC and 1 for ETH. VTS crypto quantities already
  measure underlying units. Convert exchange lots to those units once.
- Bound the market from the seed Friday through final expiry at 08:00 UTC.
  Include at least five consecutive Friday fixings with positive USD
  `close` and perpetual `mark_price`, and `perp_observed=True`.
  Only those weekly fixings enter this unhedged calculation.
- Provide unique chain rows by `exchange_time` and `contract`, with stable
  `expiry`, `strike`, `optiontype` and size. Include coin `mark_price`
  and a positive `forward_price` equal to `usd_multiplier`. Each
  provenance row must match its ticker and key, have `estimated=False`,
  `source_time` equal to the quote time and no later `forward_source`.
  Use UTC throughout. Keep unrelated estimated rows outside the packet.

## What does the hedge offset?

Run [lesson 10](delta_hedge.py) offline from the source root. The script prints
a linear sign check, one hourly statement and all eight final balances.
For unrounded data, inspect one of the accounts directly.

```python
from examples.delta_hedge import calculate

study = calculate()
case = ("long", "dynamic", "paid")
print(study.hourly.loc[case])
print(study.lots.loc[case])
print(study.totals)
```

The deterministic OCA simulation starts with 1 BTC at 03:00 UTC on 12 January
2024. At 04:00 the position is one long or short call on one BTC with a USD
100 strike. The 08:00 expiry mark is the simulated positive part of spot
minus strike divided by spot. Live marks use flat 60% annual volatility,
ACT/365, zero rates and zero carry. Divide the vanilla USD price by the
dated forward to get the inverse premium. The perpetual has its own marks.

For a linear USD illustration, a delta of 0.5 and a USD 2 rise give a
first-order gain of USD 1. Selling half a unit loses USD 1. The inverse
example settles in BTC and uses the following conversion at each observation.

- Let `q` be signed underlying units, `m` the coin mark per unit and `d`
  the call's forward delta. Let `F` and `P` be the dated forward and
  perpetual in USD per coin. The unhedged position holds zero perpetual.
  The dynamic hedge after rebalancing is `H = −q × (d − m) × F / P`
  in coin units. A positive signed exposure requires a short hedge.
- Over the next hour the call earns `q × (m₁ − m₀)`. The old hedge has
  USD face `H₀ × P₀` and earns `H₀ × P₀ × (1/P₀ − 1/P₁)` coin.
  Funding is `−H₀ × interest_1h₁`. Positive funding debits a long hedge.
  Settle both flows before moving to the new target. At expiry the
  previous hedge earns its last interval, then the position goes flat.
- The zero-cost comparison excludes funding and both fees. The paid case
  charges 0.5% of the absolute opening premium plus 3.5 basis points on
  absolute hedge turnover, including liquidation. Both cases assume mark
  fills, so execution versus mark is zero. Add gross option, hedge,
  funding and execution flows, then subtract the positive fee total once.

At 05:00 the long call gained 0.0146566 BTC while its previous hedge lost
0.0092385 BTC. Spot rose from USD 100 to 102 and the perpetual rose from
100.20 to 102.10. The call's delta changed during that hour. A discrete
hedge leaves a residual. Through expiry the paid dynamic account gained
0.0200780 BTC. Reversing the position lost 0.0214486 BTC because the
signed flows reverse and both sides still pay fees.

### Optional observed call history

Use a prepared BTC or ETH `DeribitHistory` with `calculate(history, contract=symbol)`.
Only the named call is replayed. Keep the generation manifest and provenance
with the supplied observations. For a pinned, bounded read of an existing
local OCA generation, use the following pattern.

```python
import pandas as pd
import option_chain_analytics as oca
from examples.delta_hedge import calculate


def compare_call(generation_id, symbol):
    if not generation_id:
        raise ValueError("Supply the saved generation ID")
    history = oca.load_local_deribit_history(
        "BTC", start=pd.Timestamp("2024-01-12 03:00", tz="UTC"),
        end=pd.Timestamp("2024-01-12 08:00", tz="UTC"),
        generation=generation_id,
    )
    return calculate(history, contract=symbol)
```

OCA 6.3 prior-print generations alone raise a diagnostic. They contain
estimated marks and end the option rows before expiry. Use observed live
and terminal quotes. A delivery price cannot replace the terminal mark.

- Provide the ticker, generation and inverse unit metadata described in
  lesson 9. Also set `header.settings.units.interest_1h` to
  `decimal_interval_ending`. Quantity is one underlying unit. The VTS
  crypto account already works in these units. Applying the exchange lot
  size again would misstate exposure.
- Supply consecutive UTC market hours from the NAV seed to expiry,
  including positive USD `close`, observed perpetual `mark_price`,
  `perp_observed=True`, `funding_proxy=False` and signed decimal
  `interest_1h`. The seed has no prior holding. Realised funding belongs
  to the interval ending at its timestamp.
- From the hour after the seed through expiry supply one row per hour for
  the same call, strike and maturity. Each quote needs a matching ticker,
  contract and timestamp in the provenance, `estimated=False`, a current
  `source_time` and no future `forward_source`. Include coin marks,
  positive forwards and matching USD multipliers. Live rows require delta
  and the gamma, theta and vega used by the dynamic account risk report.
  Mark fills are a simulation assumption even with observed prices.

## Which lots stay open?

Run [lesson 11](portfolio_rolls.py) offline with
`python -B examples/portfolio_rolls.py`. To inspect the roll in one put,
filter the unrounded tables by contract and decision time.

```python
import pandas as pd
from examples.portfolio_rolls import calculate

study = calculate()
t = pd.Timestamp("2024-01-19 08:00", tz="UTC")
symbol = "BTC-20240126-P-100"
print(study.choices.loc[study.choices.timestamp == t])
for table in (study.before, study.model, study.after, study.fills):
    print(table.loc[(table.timestamp == t) & (table.contract == symbol)])
print(study.nav)
```

The account starts with 2 BTC at 08:00 UTC on 29 December 2023. The next
three Fridays use simulated spots of USD 100, 100 and 106.25. OCA generates
fixed strikes of USD 87.50, 100 and 112.50 with flat 60% annual volatility,
ACT/365, zero rates and zero carry. Divide each USD quote by its dated
forward for coin per underlying unit. At expiry the simulation uses intrinsic
value divided by that day's spot. The account fills at marks without fees or
hedges. Open lots remain marked at the final observation.

1. At each Friday 08:00 UTC decision, list the following Friday expiries
   at that hour through one calendar month inclusive. On 5 January these
   are 12, 19 and 26 January and 2 February. On 12 January the window
   drops 12 January and adds 9 February.
2. Choose the closest supplied strike to current spot at each expiry.
   Use the lower strike on a tie, then the first contract ID in ascending
   order for each right. At USD 106.25 the 100 and 112.50 strikes are
   equally close. The lesson requests the 100 strike from
   `vts.short_straddles` and uses the returned put and call together.
3. Allocate 25% of the fixed trading level to each right each week.
   For four maturities the new signed allocation per leg is
   `−0.25 / 4 = −0.0625`. The two-coin level gives a position of
   −0.125 BTC per leg. This budget applies to new lots. Older lots can
   remain open. Try `calculate(allocation=0.125)` to halve new sizes.
4. Close a whole lot at expiry or after two weeks, whichever comes first.
   A close repeats the signed opening allocation. The action specifies
   the direction of the trade. Replay the five-column model log with
   closes ahead of additions and compare `fills.position_units` by ID.

On 19 January the 26 January put has the following history. Each row
describes a separate lot in the same ticker.

| Opening date | Before | Instruction | After |
| --- | ---: | --- | ---: |
| 5 January | −0.0625 | Close at the two-week limit | — |
| 12 January | −0.0625 | Keep, no instruction | −0.0625 |
| 19 January | — | Add | −0.0625 |

The total stays at −0.25 BTC for this put. Looking only at the net
quantity would hide both trades.

### Optional observed ladder

Pass a prepared BTC or ETH `DeribitHistory` to `calculate(history)`. Keep
the generation manifest and provenance. The following bounded read checks
an existing local OCA generation. Replace the dates with your Friday bounds.

```python
import pandas as pd
import option_chain_analytics as oca
from examples.portfolio_rolls import calculate


def replay_ladder(ticker, generation_id):
    if ticker not in ("BTC", "ETH") or not generation_id:
        raise ValueError("Supply BTC or ETH and a saved generation ID")
    history = oca.load_local_deribit_history(
        ticker, start=pd.Timestamp("2023-12-29 08:00", tz="UTC"),
        end=pd.Timestamp("2024-01-19 08:00", tz="UTC"),
        generation=generation_id,
    )
    return calculate(history)
```

- Supply the inverse units and exchange size described in lesson 9.
  Quantities already express underlying units. Keep the NAV seed and
  every subsequent Friday 08:00 UTC spot close and observed perpetual
  mark. This weekly unhedged calculation has no funding path.
- Provide matching provenance for each observation, with the same
  ticker, contract and time, `estimated=False`, current `source_time`
  and no future `forward_source`. Provide positive forwards, matching
  USD multipliers and stable contracts. Each selected pair needs current
  coin bids, asks, marks and deltas. Every held lot needs a mark at
  each fixing through its close, including any expiry.
- The example requires every Friday in the ladder and at least two strikes
  per expiry. A missing required side stops the replay. A filtered panel
  ranks only the supplied candidates. Claims about the full market require
  a complete chain. A prior-print cache with estimated marks or a single
  selected pair cannot establish that universe. The reader never fetches
  missing observations.

## Which hedge carries the cost?

Run [lesson 12](perp_vs_futures.py) offline with
`python -B examples/perp_vs_futures.py`. Suppose a book has negative option
delta and needs a long hedge. For one coin of perpetual exposure, a positive
funding rate is a debit. Compare that past cash flow with the prices at
which the dated hedge is currently quoted.

```python
import pandas as pd
from examples.perp_vs_futures import calculate

study = calculate()
print(study.daily[["funding_ann", "long_ann", "symbol", "hours", "basis_ann"]])
roll = pd.Timestamp("2024-01-12 08:00", tz="UTC")
print(study.basis.loc[study.basis.timestamp.between(roll - pd.Timedelta(hours=1), roll)])
print(study.daily.long_7d.iloc[-1])
```

The example uses a deterministic week of the VTS inverse panel, from the
hour ending 8 January 2024 at 01:00 UTC through 15 January at 00:00 UTC.
It treats the synthetic perpetual last price as the hourly close and uses
the panel's hourly decimal funding. There are no random draws. Dated
closes are generated separately from the perpetual using annual spreads
of +6%, −3% and +4% for the 12 January, 26 January and 29 March expiries.
Each spread scales with hours remaining on a 365-day year. The example
uses no option-implied forward.

- `hourly` shows the perpetual close in USD per coin and the funding
  rate for each completed hour. For the trailing 24 hours, sum
  `interest_1h` once and multiply by 365 for `funding_ann`. The long
  hedge receives the negative of that sum in coin per coin over the
  day (`long_24h`). Its signed annual rate is `long_ann`. The first
  23 observations have no complete day.
- `basis` lists each live symbol, expiry, rank and remaining hours at
  every observation. For simultaneous USD closes F of the future and P
  of the perpetual, `basis_ann = (F / P - 1) × 8760 / hours`. Rank 1
  means the nearest live expiry. At 07:00 UTC on 12 January the
  12 January future has one hour left. At 08:00 it drops out and the
  26 January future has 336 hours left. No expired price carries over.
- `daily` samples the nearest live future at the end of each complete
  24-hour block. The annual rates are decimals. On 9 January at 00:00 UTC
  the past day's funding was approximately +4.2437% annualised. The long
  paid that rate. The nearest future quoted +6% with 80 hours left.
  Over the full seven days the long received about 0.00062510 BTC per BTC.
  `long_7d` adds seven non-overlapping signed daily flows, while
  `funding_7d_ann` quotes the corresponding simple annual rate.

Funding describes completed intervals. The basis describes today's
price difference. A realised futures hedge return requires a position,
entry and exit prices, any roll trades and costs. The comparison supplies
no entry signal and assumes no exchange lot size or executed orders.

### Optional saved OCA responses

Give `calculate` a `SavedHistory` for BTC or ETH. This example reads
already saved, matching OCA requests. Replace the instruments, their
actual expiry times and both bounds together for another interval.

```python
from pathlib import Path
import pandas as pd
from examples.perp_vs_futures import SavedHistory, calculate


def compare_local(response_directory):
    return calculate(SavedHistory(
        perpetual="BTC-PERPETUAL",
        expiries={
            "BTC-12JAN24": pd.Timestamp("2024-01-12 08:00", tz="UTC"),
            "BTC-26JAN24": pd.Timestamp("2024-01-26 08:00", tz="UTC"),
            "BTC-29MAR24": pd.Timestamp("2024-03-29 08:00", tz="UTC"),
        },
        start=pd.Timestamp("2024-01-08 01:00", tz="UTC"),
        end=pd.Timestamp("2024-01-15 01:00", tz="UTC"),
        raw_path=Path(response_directory),
    ))
```

Use at least seven complete 24-hour blocks with aligned UTC **end times**
in `[a, b)`. Supply at least two dated symbols live at the start and
at least one live through the last observation. Only supplied maturities
are ranked. Use the same asset throughout.

| OCA route | Requested times | Fields used |
| --- | --- | --- |
| `candles` | Opens in `[a − 1h, b − 1h)` | `close` at `close_time` |
| `future_candles` | Opens in `[a − 1h, min(b, expiry) − 1h)` | `close` at `close_time` |
| `funding` | Ends in `[a, b)` | `interest_1h` at `timestamp` |

OCA's `HistoryRequest.hourly_windows` splits each route into requests of
up to four weeks. The directory needs a matching manifest and saved
pages for each request. Candle `ticks` label the hour's start. Using them
as the close would move the observation one hour early. Rolling
`interest_8h` values overlap and cannot replace hourly rates. Incomplete,
duplicate or corrupt responses stop the calculation. The reader never
downloads or repairs files.
