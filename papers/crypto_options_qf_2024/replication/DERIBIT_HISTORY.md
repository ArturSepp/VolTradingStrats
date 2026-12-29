# Replaying the weekly study with the OCA reader

*Author: [Artur Sepp](https://github.com/ArturSepp)*

The weekly out-of-sample study uses the OptionChainAnalytics (OCA) reader by default. Install the locked dependencies and the test group. Run from the checkout root with a local copy of the licensed compact inputs. The study makes no exchange requests.

## Command line

Set `$inputs` to the path of your own [market manifest](README.md#licensed-inputs). Use different output directories to keep the results separate.

```powershell
$py = Join-Path $env:VIRTUAL_ENV 'Scripts/python.exe'
$out = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
$study = 'papers.crypto_options_qf_2024.replication.run'
& $py -B -m $study --study oos --inputs $inputs --output "$out/weekly_oca"
& $py -B -m $study --study oos --inputs $inputs --reader legacy --output "$out/weekly_legacy"
```

`--reader oca` makes the default explicit. With `--study all`, the switch affects only the out-of-sample portion. To roll back, select `legacy` for that run. No package downgrade is needed. If the OCA API or an input is missing, the run fails without switching readers.

## Python

Each coin needs the candidate CSV, option trade Parquet and hourly price Parquet described in the [replication guide](README.md#licensed-inputs).

```python
import tempfile
from pathlib import Path
from papers.crypto_options_qf_2024.replication.oca_history import run_oos

raw = Path("path/to/your/prepared/trades")
out = Path(tempfile.mkdtemp(prefix="weekly-"))
run_oos(raw, out / "weekly_oca")
run_oos(raw, out / "weekly_legacy", reader="legacy")
```

Use a fresh directory for each call. Under `oos/BTC` and `oos/ETH`, `base` applies hourly funding to the end-of-hour target hedge and `held` applies it to the hedge held over the preceding hour. Both use `interest_1h`. Compare the contracts, timestamps and account ledgers before interpreting summary statistics.

The study ranks both candidate pairs by the preceding 24 hours of combined call and put volume, then distance to the dated forward and original file order. It passes only selected pairs and their prints to OCA for reconstruction. The VolTradingStrats accounting code uses those observations for both funding exposures. Observed marks and last-price proxies remain distinct. This reader leaves the historical and synchronised in-sample studies unchanged.

The methodology follows Vladimir Lucic and Artur Sepp, *Valuation and hedging of cryptocurrency inverse options*, Quantitative Finance 24(7), 851–869 (2024). The out-of-sample reconstruction is an extension. Keep licensed inputs and the resulting study reports private.
