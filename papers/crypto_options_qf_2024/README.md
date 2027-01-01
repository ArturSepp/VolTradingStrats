# Valuation and hedging of cryptocurrency inverse options

Vladimir Lucic and Artur Sepp · *Quantitative Finance* 24(7), 851–869 (2024)

Replicated with [`vol-trading-strats`](https://github.com/ArturSepp/VolTradingStrats#readme) · `pip install vol-trading-strats` · [documentation](https://voltradingstrats.readthedocs.io/en/latest/)

[Journal article](https://doi.org/10.1080/14697688.2024.2364804) · [PDF of the SSRN revision](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/btc_inverse_options.pdf) · [SSRN page](https://ssrn.com/abstract=4606748) · [LaTeX](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/btc_inverse_options.tex) · [Run the study](#run-the-study) · [Replicate a figure](#replicate-a-figure)

## Which delta hedges an inverse option?

Consider a trader who sells a one-week BTC call. The strike is in dollars. The trader receives the premium in BTC and settles the contract in BTC. How much of the perpetual should the trader buy to hedge the call?

At a forward and strike of USD 50,000, the Black delta is **0.51657**. The premium is **0.03314 BTC** per BTC of underlying. With zero carry, subtracting the premium in coin from the Black delta gives a net delta of **0.48343**. Figure 2 shows how those two initial hedges change the next day's profit and loss.

![One-day BTC profit and loss for a short call hedged at its Black or net delta, for strikes of 50,000 and 45,000 dollars](figure-2.png)

*Figure 2, recomputed from the model.* Initial BTC price USD 50,000, annual volatility 60%, seven days to expiry, one fixed hedge, zero carry, fees and funding. For the at-the-money call, the break-even BTC moves are −2.48% and +3.91% with Black delta. They are −3.05% and +3.15% with net delta. [Run Figure 2](#run-the-study) · [Original figure](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/figures/pnl_comp.pdf)

The same choice of units matters over many rolls. We compare a trader who retains gains in BTC with a trader who converts gains into dollars. The two traders size the next trade from different account balances. Figures 6 and 7 show why translating a finished BTC equity curve into USD cannot recover the USD strategy.

## Choose a starting point

| What you have | What you can calculate |
| --- | --- |
| The source checkout with the [offline environment](replication/README.md#offline) | Reprice Figures 1 and 2. Run `--fixture` for a synthetic hourly account with 60 weekly straddles. |
| Prepared historical observations | Recreate the plots for Figures 3–9 using the [historical panel layouts](replication/EXHIBITS.md#historical-figure-mode). |
| Ten saved hourly NAV series and their catalogue | Calculate [Tables 1–5](#replicate-the-tables) without reconstructing the underlying orders. |
| Licensed Deribit history | [Prepare the chains and aligned marks](replication/README.md#licensed-inputs) and run a trading study. Comparing every historical cash flow also requires the original timing, fills, funding and positions. |

## Run the study

Run from the source root after the [offline setup](replication/README.md#offline) and give each command a new directory outside the checkout.

```bash
python -m papers.crypto_options_qf_2024.replication.run --exhibit figure-1 --output OUT/figure-1
python -m papers.crypto_options_qf_2024.replication.run --exhibit figure-2 --output OUT/figure-2
python -m papers.crypto_options_qf_2024.replication.run --fixture --output OUT/fixture
python -m papers.crypto_options_qf_2024.replication.run --exhibit figure-6 --historical --inputs market.json --output OUT/figure-6
python -m papers.crypto_options_qf_2024.replication.run --study tables --inputs market.json --output OUT/tables
```

## Replicate a figure

Figures 1 and 2 run from the checkout alone. Figures 6 to 9 and all five tables are verified from saved results. Figures 3 to 5 are partly verified, because the original call histories and two strategy accounts are incomplete or missing.

The exhibit numbers follow the SSRN revision of 19 December 2026. They are the same in the published article.

| Figure | Research question | Required inputs | Status | Exhibit id |
| --- | --- | --- | --- | --- |
| [1](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/figures/delta_comp.pdf) | How do Black and net delta differ for calls and puts? | Model only. | Verified from the model | `figure-1` |
| [2](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/figures/pnl_comp.pdf) | How does the initial hedge change the profit region? | Model only. | Verified from the model | `figure-2` |
| [3](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/figures/funding_rates.pdf) | Who pays funding on each side of the hedge? | BTC and ETH hourly rates and index, daily 08:00 UTC call deltas. | Partly verified | `figure-3` |
| [4](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/figures/call_overwrite.pdf) | What exposure remains after writing a call against BTC? | Post-cost reinvested overwrite NAVs. | Partly verified | `figure-4` |
| [5](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/figures/funded_put.pdf) | How does a funded short put compare with holding BTC? | Separately sized funded put NAVs. | Partly verified | `figure-5` |
| [6](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/figures/straddle_coin.pdf) | What happens when straddle gains accrue in BTC? | BTC-sized NAV and spot. | Verified from saved results | `figure-6` |
| [7](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/figures/straddle_usd.pdf) | How does USD sizing change the return series? | Independently USD-sized NAV and spot. | Verified from saved results | `figure-7` |
| [8](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/figures/BTC_coin_regimes.pdf) | Which BTC regimes contribute to the Sharpe ratio? | BTC portfolios and actual date windows at three tenors. | Verified from saved results | `figure-8` |
| [9](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/figures/ETH_coin_regimes.pdf) | How do the contributions differ for ETH? | ETH portfolios, dates and ETH-specific regimes. | Verified from saved results | `figure-9` |

## Replicate the tables

[Tables 1 and 2](replication/EXHIBITS.md#saved-accounts-and-tables) compare weekly single legs in coin and USD. Tables 3, 4 and 5 compare multi-leg portfolios in coin at weekly, monthly and quarterly tenors. The saved NAVs cover 2 April 2019 to 15 January 2024. The illustrative figures have their own clocks and extend into May 2024.

All 1,278 printed statistics match the ten saved hourly series. This check covers the transformation from NAV to reported statistics. A trade-level reconciliation needs separate evidence.

## What readers can learn

- **Hedging.** Derive net delta for a fixed-strike call and put. Measure the effect of using the Black hedge on one-day BTC profit and loss.
- **Strategy design.** Compare an overwrite and a funded short put with a delta-hedged short straddle. Identify which risks remain after hedging, including funding and basis risk.
- **Empirical research.** Compare short volatility, skew and convexity positions across BTC and ETH. Examine how monthly market regimes contribute to reported performance at each roll tenor.

In the paper's sample implied volatility exceeded subsequent realised volatility on average, which the paper reports as a negative volatility risk premium (realised minus implied). The unhedged overwrite and funded put retained directional exposure to BTC. The regime breakdown describes the sample after the fact. No future regime label enters a trade.

## From a quote to a hedged account

Start with one weekly short straddle. Follow the same call and put from their selection through expiry. The [offline example](../../examples/inverse_straddles.py) uses simulated observations. The [paper study](replication/study.py) accepts prepared observations.

| Stage | What to inspect | Implementation |
| --- | --- | --- |
| 1. Observe the market | Which quotes, strikes, expiry and perpetual marks were known at the decision time? | [OptionChainAnalytics snapshots and input preparation](replication/inputs.py) |
| 2. Choose the contracts | Select eligible calls and puts. Record the signed weights, timestamps and reason for each selection. | [VolTradingStrats selection](../../src/vol_trading_strats/backtest/selection.py) · [Strategy weights](replication/specs.py) · [Decision trace](replication/trace.py) |
| 3. Trade and hedge | Size from equity before entry. Record option marks, fills, fees, perpetual P&L and funding in the hourly ledger. | [VolTradingStrats inverse account](../../src/vol_trading_strats/backtest/inverse.py) · [Study account](replication/study.py) |
| 4. Reconcile and report | Trace the positions through each roll. Compare independently sized coin and USD accounts. Compute performance statistics from NAV. | [Reporting with QIS](replication/tables.py) · [Historical figure calculations](replication/historical.py) |

**Which assumptions apply?** The manuscript specifies a 3 bp charge on perpetual turnover for Tables 1–5. The public `--study marks` and `--study weeks` studies use 5 bp. Keep the [paper assumptions](https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/paper/btc_inverse_options.tex) alongside the [study settings](replication/specs.py). Historical figure mode selects reporting conventions for supplied data. It does not rerun trades or change execution costs.

## What has been reproduced

The following checks distinguish the model calculations, the results computed from saved observations and the trading records that would be needed for a full replay.

| Exhibit | Verified results | Limits |
| --- | --- | --- |
| Figures 1 and 2 | Recomputed the fixed-strike deltas and one-day hedging P&L from the model. Independent calculations check both plots. | No market history is required. |
| Figure 3 | Checked the saved perpetual quotes and long funding curves for BTC and ETH. Generated data test the timing and signs of both call hedges. | The original daily 08:00 UTC call selections and deltas are incomplete. Neither full hedge history has been reproduced. |
| Figure 4 | Checked the BTC benchmark and the original chart annotations. | The post-cost reinvested call overwrite account is missing. Its strategy curve and regression remain unverified. |
| Figure 5 | Checked the BTC benchmark and the original chart annotations. | The independently sized funded put account is missing. Its strategy curve and regression remain unverified. |
| Figures 6 and 7 | Matched both short straddle accounts in BTC and USD, all 1,068 scatter observations and the regime shading to saved results. | The coin and USD accounts use different sizing. The original trades and separate option and hedge contributions remain unverified. |
| Figures 8 and 9 | Recomputed all 270 signed regime contributions and 90 totals from saved BTC and ETH portfolios at three tenors. | This verifies the attribution conditional on the supplied portfolio values. |
| Tables 1–5 | Matched all 1,278 printed statistics in 142 rows from ten saved hourly net asset value (NAV) series. | Reconstructing the accounts requires the original hourly option chains and trade records. The full cash flows remain unverified. |

Use [historical figure mode](replication/EXHIBITS.md#historical-figure-mode) for the original reporting conventions in Figures 3–9. The default conventions differ in funding timing, return sampling and regime attribution. For Figures 3–5 the historical mode has been tested on generated inputs only. The later out-of-sample study is separate from the article.

## Inputs and software

The offline examples use synthetic data. The example file named `published.csv` contains rounded simulated results. The historical checks used private inputs. The code distribution excludes the manuscript, original illustrations, market data, saved accounts and historical controls. Supply your own authorised inputs outside the checkout. The [input guide](replication/README.md#licensed-inputs) explains which observations each study needs.

The public checkout uses Python 3.12 with OptionChainAnalytics 6.3.0 and QIS 6.6.0. The earlier verification used Python 3.12, [VolTradingStrats](https://github.com/ArturSepp/VolTradingStrats/tree/0b9af1a35022b24e16048b8d283b5006edf8413e), OptionChainAnalytics 6.3.0 and QIS 6.6.0 with PyArrow and pytest. Run the commands from the directory containing `papers/`. The model calculations follow the equations in the article. The [StochVolModels comparison](https://github.com/ArturSepp/StochVolModels/blob/8215acb37c61b0817a5fa84ef0a2a6977e739a66/papers/inverse_options_qf_2023/compare_net_delta.py) supplies the reference grids for Figures 1 and 2.

<details>
<summary>Rebuild the manuscript PDF</summary>

To rebuild the PDF without overwriting the submitted copy, copy the `paper/` directory to a separate location. Run these commands in the copy.

```sh
pdflatex btc_inverse_options.tex
bibtex btc_inverse_options
pdflatex btc_inverse_options.tex
pdflatex btc_inverse_options.tex
pdflatex btc_inverse_options.tex
```

</details>

## Citation

```bibtex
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

The MIT licence of the software does not cover the manuscript, its LaTeX source and its figures under `paper/`, which remain the authors' work.

## Further resources

[Detailed replication guide](replication/README.md) · [Conventions and data fields](replication/EXHIBITS.md) · [Verification by exhibit](#what-has-been-reproduced) · [Separate out-of-sample study](replication/DERIBIT_HISTORY.md)
