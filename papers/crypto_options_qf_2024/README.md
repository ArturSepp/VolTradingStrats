# Valuation and hedging of cryptocurrency inverse options

Vladimir Lucic and Artur Sepp, [*Quantitative Finance* 24(7), 851–869 (2024)](https://doi.org/10.1080/14697688.2024.2364804).

The repository includes the [SSRN revision of 19 December 2026](paper/btc_inverse_options.pdf) and its [LaTeX source](paper/btc_inverse_options.tex). The bibliography and all nine figures are included.

To rebuild the PDF without overwriting the submitted copy, copy the `paper/` directory to a separate location. Run these commands in the copy.

```sh
pdflatex btc_inverse_options.tex
bibtex btc_inverse_options
pdflatex btc_inverse_options.tex
pdflatex btc_inverse_options.tex
pdflatex btc_inverse_options.tex
```

The replication code follows the exhibit numbering in this revision. Start with the [offline examples](replication/README.md#offline) to calculate Figures 1 and 2 or run a simulated options account. The [exhibit guide](replication/EXHIBITS.md) gives the input fields, clocks, currency conventions and commands for each figure and table.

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
