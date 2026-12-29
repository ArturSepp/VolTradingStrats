# Replicating the exhibits

Lucic and Sepp, *Quantitative Finance* 24(7), 851–869 (2024). These identifiers follow the SSRN revision of 19 December 2026. See the [verification results](../README.md#what-has-been-reproduced) for the available historical evidence and missing account histories.

## Choose a calculation

Run these commands from the repository root with the documented [research environment](README.md#offline). Give each exhibit an empty directory. Commands save the plotted arrays or statistics as CSV and write a `result.json` with the source type and row counts. A figure also produces a PNG. The offline example compares synthetic values only.

```powershell
$study = 'papers.crypto_options_qf_2024.replication.run'
$out = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
& $py -B -m $study --reference --output "$out/example"
& $py -B -m $study --exhibit figure-1 --output "$out/deltas"
& $py -B -m $study --exhibit figure-2 --output "$out/pnl"
```

For any other row, copy [market.json](market.json) outside the checkout. Set its roots relative to that copy or give explicit local absolute directories. Set `$inputs` to that private manifest. Keep the version, units and conventions unchanged. The optional boolean `synthetic` identifies generated panels for demonstrations. Use `true` for generated data. Never put credentials, subscriptions, filled manifests, market data, NAVs or generated account results in Git. These commands do not download data.

```powershell
& $py -B -m $study --exhibit table-3 --inputs $inputs --output "$out/t3"
& $py -B -m $study --exhibit figure-8 --inputs $inputs --output "$out/btc-regimes"
& $py -B -m $study --study tables --inputs $inputs --output "$out/all-tables"
```

Substitute any identifier in the first column. Only the first two figures have been checked from the model alone. The tests for all other rows use generated inputs. A successful calculation from supplied panels does not certify the underlying trades or the historical result.

| Identifier | Subject | Required observations | Check |
| --- | --- | --- | --- |
| `figure-1` | Fixed-strike call and put | Model parameters | Black and net delta at 1,000 forwards and at the initial forward |
| `figure-2` | One-day hedged short calls | Model parameters | Two strikes, two hedges, 10,000 spot prices |
| `figure-3` | Reported funding and hedge payments | BTC and ETH hourly rates, index and 08:00 call deltas | Rates, three signed daily flows and cumulative amounts per coin |
| `figure-4` | BTC short call overwrite | `BTC_overwrite.csv` | Coin and USD performance and scatter |
| `figure-5` | BTC funded short put | `BTC_funded_put.csv` | Coin and USD performance and scatter |
| `figure-6` | Short straddle, coin account | `BTC_straddle_coin.csv` | Coin account valued in both currencies |
| `figure-7` | Short straddle, USD account | `BTC_straddle_usd.csv` | Independently sized USD account in both currencies |
| `figure-8` | BTC regime contributions | BTC coin NAVs at three roll tenors and their dates | Counts, contributions and total Sharpe per tenor |
| `figure-9` | ETH regime contributions | ETH coin NAVs at three roll tenors and their dates | Classify ETH months separately |
| `table-1` | Weekly single legs in coin | Catalogue entries 1, BTC and ETH | 26 rows, 234 cells |
| `table-2` | Weekly single legs in USD | Catalogue entries 2, BTC and ETH | 26 rows, 234 cells |
| `table-3` | Weekly multi-leg portfolios in coin | Catalogue entries 3, BTC and ETH | 30 rows, 270 cells |
| `table-4` | Monthly multi-leg portfolios in coin | Catalogue entries 4, BTC and ETH | 30 rows, 270 cells |
| `table-5` | Quarterly multi-leg portfolios in coin | Catalogue entries 5, BTC and ETH | 30 rows, 270 cells |

## Model values

[Model code](model_figures.py) uses the engine's undiscounted inverse premium and signed forward delta. The [original comparison script](https://github.com/ArturSepp/StochVolModels/blob/8215acb37c61b0817a5fa84ef0a2a6977e739a66/papers/inverse_options_qf_2023/compare_net_delta.py) fixes the grids. The study has no import from that paper. Both grids run from 35,000 to 65,000 USD per BTC. The initial price is 50,000, annual volatility is 60% and the term is seven days on a 365-day year.

With zero carry, let `v = V / S` denote the coin value of an option with dollar price `V`. Net delta is Black delta less `v`, for both rights. For a short call with strike 50,000 or 45,000 the one-day P&L in BTC is `v₀ − v₁ + h₀ (S₁ − S₀) / S₁`. The hedge stays at its inception value and the final call has six days to run. The two legs have unit multiplier and incur no fees or funding. `profit_grid.csv` gives the first and last profitable grid observations. `breakevens.csv` gives numerical roots within the grid. A blank upper root for the 45,000 Black hedge means that the profit remains positive at +30%.

## Saved accounts and tables

Use `marks/archive_check.csv` with the three fields `table,coin,source`. Table numbers are integers 1–5. Supply one unique CSV basename in `archive` per table and coin. Repeated identity rows are accepted. Metric columns in the catalogue are ignored. One table uses only its two files. The combined command requires ten distinct files and writes `archive/tables.csv`. No raw chains, historical reference bundle, OOS cache or response analysis is required.

Use UTC timestamps in the first CSV column, exactly 41,977 consecutive hours from 2 April 2019 00:00 through 15 January 2024 00:00 inclusive. Each column must have positive finite values. Label the underlying USD index `BTC` or `ETH` and supply the 12 or 14 matching strategy names from [strategies(table)](specs.py), including their capitalisation. The reader puts the benchmark first. It takes daily midnight NAVs and recomputes 142 series × nine statistics across all tables. [Metric conventions](tables.py) use elapsed years of 365.25 days, daily log volatility scaled by √365, zero-rate Sharpe, and Wednesday simple-return regressions with intercept scaled by 52. Total return, CAGR, volatility, drawdown, annual alpha and R² are in percent. Sharpe, skew and beta are dimensionless.

## Prepared figure panels

This section describes the default mode. For the reporting conventions used in the original empirical plots, see [Historical figure mode](#historical-figure-mode).

The `panels` directory holds local CSVs with one timestamp column followed by the named fields. Use ISO 8601 UTC timestamps with an explicit offset, for example `2019-04-02T00:00:00+00:00`. Preserve the original calendar and currency. Resolve gaps and source times against the authorised history before exporting. A shifted clock, duplicate row or missing observation cannot be corrected by moving a label or filling a future quote backwards.

**Figure 3.** Supply `BTC_funding.csv` and `ETH_funding.csv`. Use consecutive hours from 1 April 2019 00:00 to 6 May 2024 00:00 UTC, the plotting window selected by the research runner. Include positive `index_price`, signed decimal `funding_rate` as quoted for eight hours, and `call_delta` only at 08:00 UTC each day. Leave delta empty at other hours. This is the raw long weekly ATM call delta in [0, 1]. Keep the reported quote separate from the realised hourly interest used in the synchronised strategy.

The upper panels show the hourly observations in their original eight-hour units. For the lower panels take the mean in each UTC block starting at 00:00, 08:00 and 16:00. Sum the three means for a complete day. For daily rate `r` and prior day's 08:00 delta `d`, the flows are `−r` on one long perpetual, `−dr` on the short call's hedge and `+dr` on the long call's hedge. These are signed payments in coin per unit. The first day establishes the hedge and the last midnight is a quote only. This descriptive calculation uses completed days. It makes no intraday trading decision from a later block mean. Both historical endpoints, the actual hedge series and session exceptions still need an independent comparison for each asset.

**Figures 4–7.** Each file supplies `index_price,nav_coin,nav_usd` for BTC at UTC midnight. The simulation window starts 1 April 2019. The runner starts reported performance on 2 April and ends at 6 May 2024 inclusive. Supply the actual post-cost strategy account in both denominations. Check that USD NAV equals BTC NAV times the contemporaneous USD index. The comparison holds one BTC. Figure 7 requires accounts sized under USD accounting. Converting Figure 6 to dollars does not recover them. Account attribution and execution costs require the underlying ledgers.

[Panel calculations](panels.py) report CAGR, daily log volatility, zero-rate Sharpe and maximum drawdown as decimals or ratios. A constant coin holding has undefined Sharpe. The scatter uses complete Wednesday-to-Wednesday log returns and a quadratic fit with an intercept and adjusted R². The caption of Figure 4 specifies weekly returns, while the candidate runner for Figures 4 and 5 requests daily returns. The PNG follows the caption. Both sets of observations and fits are exported for those two figures. Check the original plot arrays before choosing a historical convention.

**Figures 8–9.** For each asset replace `COIN` with `BTC` or `ETH`. Supply `COIN_windows.csv` with columns `tenor,start,end`, one row per `1w`, `1m` and `1q`. Use the actual UTC midnight endpoints from each series. Supply the matching `COIN_benchmark_strats_a_1wCoin.csv`, `COIN_benchmark_strats_a_1mCoin.csv` and `COIN_benchmark_strats_a_1qCoin.csv` as uninterrupted daily closes with the benchmark and Table 3 strategy labels. The runner selects the Figures vintage. The six corresponding FinalFigures entries have matching archived checksums. The table clock does not determine the dates of these panels. Check the original frequency, dates and sampled values before asserting historical parity.

The default classification uses consecutive calendar month-end simple returns of the underlying within each sample. Values at or below the 16th percentile are bear observations and those at or above the 84th are bull observations. The rest are normal. Shading and attribution are descriptive. No regime label affects orders, positions or funding. For each strategy let `s` be the sample standard deviation of its monthly returns over all months. The arithmetic contribution is `√12 × regime frequency × regime mean / s`. The contributions sum to the unconditional arithmetic Sharpe on the same months. The output includes counts and per-month labels.

## Historical figure mode

Use `--historical` with `--exhibit figure-3` through `figure-9` to apply the [historical reporting calculations](historical.py) to prepared observations. Omitting the flag keeps the [default panel calculations](panels.py). The flag is unavailable for model illustrations, tables, preparation and trading studies.

Use a separate copy of the version 1 manifest with `roots.panels` pointing to the historical files. Keep the template conventions. Some filenames recur across modes with different fields or clocks. Give each run its own empty output directory. For generated data, set `synthetic` to `true`.

```powershell
& $py -B -m $study --exhibit figure-6 --historical --inputs $historicalInputs --output "$out/historical-6"
& $py -B -m $study --exhibit figure-8 --historical --inputs $historicalInputs --output "$out/historical-8"
```

Set `$historicalInputs` to the path of that copy. The PNG and `result.json` identify the historical conventions and the source type. The CSVs contain the plotted observations, calculations and dates. The method is deterministic. A successful calculation establishes what follows from the supplied inputs. It cannot establish the fills, fees, funding ledger or terminal positions of the original trades.

### Prepared observations

All timestamps below are UTC. Use the first CSV column for timestamps. Prices are USD per coin. The strategy accounts record post-cost values of inverse option positions. Premium and settlement are in the underlying coin with one underlying unit per contract and multiplier one. USD sizing and USD reporting are separate choices.

| Figure | Files and columns after the timestamp | Historical clock |
| --- | --- | --- |
| 3 | `BTC_funding.csv` and `ETH_funding.csv` with `index_price,funding_rate,call_delta` | Hourly from 1 April 2019 00:00 through 6 May 2024 00:00 |
| 4, 5 | `BTC_overwrite.csv` and `BTC_funded_put.csv` with `index_price,nav_coin,nav_usd` | Daily at 08:00 from 2 April 2019 through 6 May 2024 |
| 6 | `BTC_straddle_coin.csv` with `index_price,nav_coin` | Daily at 00:00 on the same dates. Scale the coin-sized account to one initial BTC. |
| 7 | `BTC_straddle_usd.csv` with `index_price,nav_usd` | Daily at 00:00 on the same dates. Use the independently USD-sized account scaled to the original USD deposit for one BTC at the 1 April reference. |
| 8, 9 | The three benchmark files and tenor windows per asset described in [Prepared figure panels](#prepared-figure-panels) | Use each tenor's actual UTC midnight endpoints, including both partial months. |

**Funding.** Supply the raw long weekly ATM call delta at every 08:00 observation only. The first hedge is flat. Each subsequent payment uses the preceding 08:00 delta. Each quoted rate is a decimal for eight hours. Average the observed quotes in each eight-hour block and sum the block means by day. Include the first day and the last midnight group. Leave any missing interior rate blank. The historical sum skips empty blocks and records zero for a day with no quotes. Use `quote_count` and the hourly file to distinguish missing coverage from zero rates. The two endpoint rates and every scheduled delta are required.

For a positive rate the long perpetual pays funding. The short call hedge pays the rate times the previous delta, and the long call hedge receives the same amount. Read the perpetual at midnight and the hedges at `hedge_time` in the daily and cumulative files. These are descriptive cash flows for a one-coin position. The original daily call selections and deltas are required to reproduce the full hedge histories.

**Account levels.** Let $S_t$ be BTC spot, $B_t$ the BTC value and $U_t$ the USD value. Subscript zero denotes the first reported observation. Figures 4 and 5 require $U_t = S_t B_t$ for the reinvested account. Figure 6 uses $U_t = S_0 + (B_t - 1) S_t$. Figure 7 uses $B_t = U_0 / S_0 + (U_t - U_0) / S_t$. The latter two formulas translate subsequent P&L while keeping the opening deposit fixed in its opening units. The long-only comparison holds one BTC. Preserve the native account series for each figure.

**Scatter.** Use daily simple returns for Figures 4 and 5, as in the plotted axes. Figures 6 and 7 use Wednesday simple returns with the first and last partial intervals. The historical reporting clock ends at 23:00 on 6 May. Spot carries its last midnight observation through that hour. The NAV series ends at midnight. The reporting code samples first, then carries the last sampled NAV into the final row. This produces a zero terminal strategy return alongside the spot change. This convention applies only to the plotted scatter. The level curves and performance statistics retain the actual last daily NAV. The quadratic fit includes an intercept and reports ordinary R².

**Regimes.** Sample the two endpoints and intervening calendar month ends. Assign simple benchmark returns to bear, normal and bull intervals at the 17th and 83rd percentiles, with ties at a cut assigned to the lower interval. The historical sample gives 62 intervals. Classifications use the full sample for display only. They never enter portfolio selection, hedge orders or cash flows.

For regime $g$, let $p_g$ be its sample frequency and $m_g$ its mean simple return for the strategy. Set $a_g = \exp(12 p_g m_g) - 1$. Let $G$ denote compound annual growth over elapsed days divided by 365.25 and $s$ the sample standard deviation of daily log returns times $\sqrt{365}$. The coloured segments in Figures 8 and 9 show

$$
C_g = \frac{a_g + p_g (G - \sum_j a_j)}{s}.
$$

The black marker shows $G/s$, the sum of the signed contributions. The [2024 QIS classifier](https://github.com/ArturSepp/QuantInvestStrats/blob/511a7805bae58977e34266a98530fd92735ee8be/qis/perfstats/regime_classifier.py) defines the growth adjustment. The [historical scatter code](https://github.com/ArturSepp/QuantInvestStrats/blob/511a7805bae58977e34266a98530fd92735ee8be/qis/plots/derived/returns_scatter.py) selects relative returns and both endpoints.

**Verification limits.** Saved straddle levels, scatter points and regime charts support the reporting checks for Figures 6–9. The original option and hedge attribution is incomplete. Figures 3–5 still require the missing daily call histories and the separately sized overwrite and funded put accounts for full replication. A benchmark alone cannot supply those positions.

## Reconstructing trades

A NAV calculation starts after transaction costs, fills, settlement and funding. Reconstructing it requires the original point-in-time chains and perpetual observations, initial holdings, decision and expiry clocks, account sizing, hedge thresholds, execution prices, fees and alignment rules. A data subscription alone cannot supply an author's historical preparation choices.

1. Prepare licensed Deribit observations outside the checkout. The [input layouts](README.md#licensed-inputs) specify raw option, perpetual and aligned mark fields. Keep exchange time, expiry and any source clocks in UTC. Validate matched symbols, unit multiplier, signed delta, decimal IV, positive dated forward and nonnegative open interest. For raw snapshots, omit unavailable contracts. Never present an old quote with a fresh timestamp. Eligible entries need live uncrossed two-sided prices. Subsequent estimated marks identify the previous complete observation of the same symbol. The legacy replay requires the full original OCA schema.
2. Supply the aligned hourly index, execution, mark, funding and source flags under `marks`. Build any funding or market proxies only from information available at the observation time. For `--prepare`, put the two hourly option Feathers under `raw`. Use the same private manifest and external output directory for `--prepare` followed by `--study marks` or `--study weeks`. Preparation writes decisions and selected quotes under `market/` in that output directory. It does not create the NAV catalogue, derive original alignments or infer an entitlement.
3. `--study archive` additionally runs a weekly BTC sensitivity. It needs the BTC perpetual Feather, aligned BTC inputs, and the original `BTC_rolls.feather` and `BTC_marks.feather` under the manifest’s `archive` root. Without matching files, use saved NAVs for tables or the offline model commands. Historical account parity requires a separate reconciliation of every roll and cash flow.
4. Keep the 261 completed weeks, the 107-week out-of-sample reconstruction and later response analysis separate. The [OOS reader](DERIBIT_HISTORY.md) consumes candidate metadata, trade tapes and hourly prices for both assets. The combined `--study all` command calculates the studies without a comparison to original controls. These studies are unnecessary for the five NAV tables.

## Offline verification

```powershell
$code = 'papers/crypto_options_qf_2024/replication'
& $py -B -m pytest -q -rs -m 'not local_data' "$code/tests/test_model_figures.py" "$code/tests/test_exhibit_contracts.py" "$code/tests/test_historical.py"
```

The [model checks](tests/test_model_figures.py) reprice calls independently in USD and derive put delta by parity. The [contract checks](tests/test_exhibit_contracts.py) exercise the default commands and reject wrong units, shifted timestamps and missing files. The [historical checks](tests/test_historical.py) independently calculate funding, translated P&L, return samples, regression fits and signed contributions. All three suites use generated inputs and require no credentials or private adapters.
