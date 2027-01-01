Cryptocurrency inverse options
==============================

*Author:* `Artur Sepp <https://github.com/ArturSepp>`__ / *First recorded:* `2026-12-27 <https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361>`__

Implemented in `VolTradingStrats <https://github.com/ArturSepp/VolTradingStrats>`__.
Software citation: `CITATION.cff <https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff>`__.

The source checkout includes code for Vladimir Lucic and Artur Sepp,
`Valuation and hedging of cryptocurrency inverse options <https://doi.org/10.1080/14697688.2024.2364804>`_
(2024). The exhibit numbers follow the December 2026 SSRN revision.
Read the `verification summary <https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/README.md#what-has-been-reproduced>`_
and the `input guide <https://github.com/ArturSepp/VolTradingStrats/blob/main/papers/crypto_options_qf_2024/replication/EXHIBITS.md>`_
before interpreting historical results.

Offline study
-------------

From the checkout root, use a Python 3.12 environment with the installed engine
and test dependencies. Choose new output paths for every run.

.. code-block:: console

   $ python -m papers.crypto_options_qf_2024.replication.run --fixture --output synthetic-output/fixture
   $ python -m papers.crypto_options_qf_2024.replication.run --reference --output synthetic-output/reference
   $ python -m papers.crypto_options_qf_2024.replication.run --exhibit figure-1 --output synthetic-output/deltas
   $ python -m papers.crypto_options_qf_2024.replication.run --exhibit figure-2 --output synthetic-output/pnl

The fixture replays 60 rolls over 10,081 hourly observations. The zero-rate
Sharpe divides annualised compound growth by daily log volatility scaled
by the square root of 365. The comparison checks 18 rounded cells against
the same generated sample at full precision. The last two commands compute
fixed-strike deltas and one-day hedging profit and loss.

Historical exhibits
-------------------

Supply a local copy of ``market.json`` with ``--inputs``. Tables 1 through 5
use ten saved hourly net asset value series. Figures 3 through 9 need
prepared panels. For these figures, ``--historical`` requests the original
reporting conventions. The default retains the synchronised calculations.
The original hedge histories for Figure 3 and the strategy accounts for
Figures 4 and 5 remain incomplete. Figures 6 through 9 and the tables
were checked against saved inputs. Trade-level reconstruction remains open.
The separate weekly out-of-sample study extends the article.
