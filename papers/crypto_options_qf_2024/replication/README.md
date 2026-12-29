# Inverse options · Quantitative Finance

[Lucic and Sepp (2024)](https://doi.org/10.1080/14697688.2024.2364804). Run from a source checkout with the engine and the test dependencies installed. Use the [repository setup instructions](../../../README.md) and the `test` dependency group. With uv, set `UV_PROJECT_ENVIRONMENT` to your external Python 3.12 environment and run `uv sync --locked --group test` there from the source root. The study is part of the source distribution.

See the [verification results for each exhibit](../README.md#what-has-been-reproduced) and the [exhibit guide](EXHIBITS.md) for commands and input layouts. Figures 1 and 2 use the paper's model parameters. Figures 3–9 use supplied panels. The five tables can be calculated from saved hourly NAVs without running the underlying trading accounts.

## Offline

Activate the Python 3.12 environment containing the installed engine, PyArrow and pytest. The PowerShell examples use its Windows interpreter. On other platforms set `$py` to the corresponding interpreter in that environment.

Use a new or empty output directory for each exhibit. The synthetic fixture and reference commands can also print results without saving them. Use `--inputs` and `--output` for historical work. Keep inputs and results outside the checkout.

```powershell
$py = Join-Path $env:VIRTUAL_ENV 'Scripts/python.exe'
$study = 'papers.crypto_options_qf_2024.replication.run'
$out = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
& $py -B -m $study --fixture --output "$out/fixture"
& $py -B -m $study --reference --output "$out/reference"
& $py -B -m $study --exhibit figure-1 --output "$out/deltas"
& $py -B -m $study --exhibit figure-2 --output "$out/pnl"
& $py -B -m pytest -q -m "not local_data" papers/crypto_options_qf_2024/replication/tests
```

- `--fixture` uses 60 predetermined synthetic ATM pairs. VolTradingStrats sizes and values the positions for 10,081 hours. QIS computes two rows of statistics. With `--output` the command saves the signed model, actual lots, hourly and roll ledgers and metrics. The seven cash flows are option change, entry versus mark, option fee, perpetual change, execution versus mark, hedge fee and funding.
- `--reference` compares the two generated CSVs in [example](example/manifest.json). The rounded and full precision inputs come from the same fixture. The 18 reported cells demonstrate the comparison procedure only. The historical reference comparison is unavailable in the offline distribution. This command needs no market observations.
- The model figures run without market inputs, private runners or a second checkout. The synthetic study and generated panel tests do not establish historical parity.

## Two independent layers

The historical account selector uses the legacy schedule and joint ATM rule. The synchronised studies keep the native dated order grid and [signed strategy weights](specs.py) for `backtest_inverse`. [Decision traces](trace.py) write `model.csv` with the symbol, decision and source times, selection reason and signed ratio before each replay. The account nets coincident contracts, sizes the remainder on pre-entry equity and records `positions.csv`, `ledger.parquet` and `rolls.csv`. A zero net leg can appear in the model without a fill. Each roll reconciles by signed category to the ledger. Risk overlays are off.

## Licensed inputs

Use a copy of [market.json](market.json) with directories relative to that file or absolute directories. Pass `--inputs path/to/market.json` to each study command. Only the named directories depend on the local layout. Keep units unchanged.

| Manifest root | Required observations |
|---|---|
| `raw` | `{coin}_freq_H.feather` and `{coin}_perp_freq_H.feather` |
| `marks` | `{coin}_inputs.csv.gz` for market alignment and `archive_check.csv` for archived tables |
| `archive` | Ten hourly NAV CSVs identified by table, coin and source basename. The optional BTC archive replay also needs `BTC_rolls.feather` and `BTC_marks.feather`. |
| `oos` | `{coin}_meta.csv`, `{coin}_raw.parquet` and `price_{coin}.parquet` |
| `panels` | Prepared series for Figures 3–9 |

For Figures 3–9, set the separate `panels` root in the private manifest. See the [panel layouts](EXHIBITS.md#prepared-figure-panels). Supply both BTC and ETH for the tables and the joint studies. The package cannot recreate missing observations from published statistics. Keep these inputs, comparator exports and all historical output files private.

1. Prepare the hourly Feather chains with UTC nanosecond `exchange_time` and `expiry`, exact Deribit `contract`, `optiontype` (C/P), `strike`, `underlying_price` (dated forward), `mark_price`, `bid_price`, `ask_price`, annual decimal `mark_iv`, signed forward `delta` and `open_interest`. Use one effective quote per clock and symbol. The original archive tests need the full OCA schema including Greeks, IV sides, `usd_multiplier`, `contract_size`, `mat_id` and `ttm`. Supply the companion perpetual with UTC `timestamp`, index, mark, last, close and original `funding_rate`. Preserve the full feed for the endpoint diagnostic. The inverse study uses one underlying unit per signed ratio. Exchange size increments do not scale this account.
2. For aligned marks build a UTC hourly CSV indexed by observation time with USD `index_price`, perpetual `mark_price` and `last_price`, `perp_observed`, `spot_source`, `source` and signed hourly decimal `fund`. Preserve the original labels `perpetual index`, `option index` or `trade` and the realised or proxy funding label. Align using only observations available by the hour. Use a completed hour for proxies. Preserve any source clocks as UTC. A crossed or missing quote cannot provide an entry midpoint. Intrahour valuations use marks. Missing active quotes use the most recent complete IV and forward basis of the same contract and retain the estimate flag and earlier time.
3. The OOS candidate file needs one row per weekly decision and strike with `t` (Friday 08:00 UTC in Unix milliseconds), `K`, `C`, `P`, `fw` and positive `forward_age_s`. Preserve row order. Supply the eligible neighbouring strikes from the licensed candidate snapshot and the last dated forward strictly before the decision. The tape uses that zero-based row as `pair` and includes `t`, `K`, `timestamp` in Unix milliseconds, `trade_seq`, `cp` (+1 or −1), `amount`, `index_price`, coin `price` and `mark_price` and annual percentage `iv`. Include at least the preceding 24 hours and observations through expiry. Retain the last valid earlier print for every valuation. The hourly price file uses a Unix millisecond index with `index_price`, `interest_1h`, `perp` (execution or completed candle close), nullable `perp_obs` at weekly boundaries and `delivery` for diagnostics. The default OCA reader also requires `interest_8h`, `prev_index_price` and `mark_proxy`. The proxy must equal `perp_obs` where observed and `perp` elsewhere. The cache preserves the boundary hour without an exact print time.
4. For the archived tables supply the catalogue columns `table`, `coin` and `source` and hourly NAVs. See [saved accounts and tables](EXHIBITS.md#saved-accounts-and-tables).

## Additional studies

Use `--prepare` before `--study marks` or `--study weeks` with the same external output tree. The [exhibit guide](EXHIBITS.md) describes the additional inputs for `--study archive`. The [out-of-sample reader](DERIBIT_HISTORY.md) supports `--study oos`. The optional `--study all` runs the archive, marks, completed weeks and out-of-sample calculations after preparation. It requires all four sets of inputs. It does not generate an independent comparison with the authors’ original accounts.

## Observation and accounting conventions

[Inputs](inputs.py) select contracts from Friday 08:00 OCA slices using open interest. Each active hour joins the option quote to the aligned index, perpetual and realised funding file `{coin}_inputs.csv.gz`. The file already identifies spot, perpetual and rate proxies. Missing contracts use the last valid IV and forward basis for the same symbol. Each observation retains its source time and estimate flag.

[Trade reconstruction](trades.py) reads only contract identities, strikes, the decision clock and prior dated-forward quotes from `{coin}_meta.csv`. It reselects strikes from `{coin}_raw.parquet` and excludes trades at or after each decision. It infers forward basis from trade IV and implied volatility from the recorded mark. The same volatility prices both legs. The `price_{coin}.parquet` feed supplies index and realised hourly funding. Perpetual marks are available at roll boundaries, with completed candle closes between them. The cache preserves the boundary hour for these perpetual observations, without an exact pre-boundary print timestamp.

The installed VolTradingStrats engine sizes net contract orders from the opening equity of each roll. It uses dated forwards for net delta, marks for hedge valuation and last prices for execution. At a shared boundary the old options settle to index intrinsic before the new entry. A single net hedge trade incurs the hedge fee. The hourly rate is already a decimal for the ending interval. The standard and base cases fund the end target, flat at expiry. The held cases fund the incoming hedge. Rates are never divided by eight a second time.

Each study exports the selected positions, signed flow components, hedge and opening and closing NAV. The hourly ledger combines simultaneous settlement and entry. The roll ledger separates them. Amounts are in account units and returns are measured against pre-entry equity. Table 2 is in USD. The remaining strategies are in coin.

[Tables](tables.py) use 365.25 elapsed days per year for CAGR, sample daily log volatility times √365, RF0 Sharpe and whole Wednesday simple returns with the intercept scaled by 52. The matched-week analysis adds cash endpoints around the 08:00 trades for the midnight volatility series. Weekly Sharpe uses the mean and sample standard deviation of weekly simple returns scaled by √52. Mark tables and completed-week rates are percentages. OOS results are decimals. The break-even fee re-runs the account at each trial rate, including the impact on future sizing.

The supplied NAVs determine the calculated statistics. The original unrounded controls are excluded. Reconcile decisions, sources and quantities before comparing performance.
