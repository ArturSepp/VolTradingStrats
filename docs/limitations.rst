Limitations
===========

*Author:* `Artur Sepp <https://github.com/ArturSepp>`__ / *First recorded:* `2026-12-27 <https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361>`__

Implemented in `VolTradingStrats <https://github.com/ArturSepp/VolTradingStrats>`__.
Software citation: `CITATION.cff <https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff>`__.

The package is tested on Python 3.12 and installs on 3.12 or later. Run ``python -m pip install vol-trading-strats``. The lessons require the source checkout. Local verification covers Windows. The examples are deterministic teaching cases. Overlapping opportunities are dependent, so a grouped mean cannot be read as an investable path.

The selector assumes a single underlying, a common expiry per package and usable quotes. The account uses the given clock and settlement policy. Stale marks can distort risk and a missing tradable close can prevent replay. An equity stop is evaluated on observed marks and cannot guarantee an exit price or cap losses through gaps.

Settlement and fee assumptions
-------------------------------

Layer 1 identifies contracts and dates. It supplies no settlement values. The hourly ledger uses a single index observation at expiry. Deribit uses a 30-minute time-weighted average price (TWAP) ending at 08:00 UTC. From 1 August 2026 an in-the-money inverse option settles into an expiring inverse future at the strike. The future then settles in coin, preserving the cash economics. The ledger models the cash result and omits the intermediate future. See `Deribit inverse options <https://support.deribit.com/hc/en-us/articles/31424939096093-Inverse-Options>`_.

Fee inputs are dated assumptions. Lessons five through eight use the `Deribit fee schedule <https://support.deribit.com/hc/en-us/articles/25944746248989-Fees>`_ reviewed on 26 December 2026 for Friday BTC and ETH inverse options and perpetual hedge rates. The entry cap uses midpoint premium by assumption. The 5 bp hedge fee comes from the replication study. No scenario simulates maker or taker routing. The synthetic path gives no estimate of market performance.

The weekly IV spread compares a quote with one subsequent sample. A volatility
difference and a variance difference have distinct units. The sample gives no
forecast of an expected premium. Discrete hedging, execution and carry can
produce a loss even when entry IV exceeds realised volatility.

OCA picks the nearest clean delta on its own generated chains. A minimum
tenor can select a later expiry. An observation without an eligible expiry
keeps its timestamp and a missing quote. The trading experiment uses a
different market and requires both absolute deltas in [0.20, 0.30] on
one weekly expiry. A missing wing invalidates the comparison. The imposed
smile stays fixed by contract. A risk reversal measures the relative price
of two wings. It does not measure realised skewness or isolate a skew premium.

The butterfly quote measures smile curvature. The four-leg trade also has
delta, gamma and vega exposure. Equal counts of bought and sold options do
not guarantee zero vega. The comparison fixes dates, market, initial coin NAV
and fees. It gives each strategy its own quantities and hence a different
risk budget. The seeded path cannot establish a convexity premium.

Order queues, market depth, broker margin schedules and operational fills are outside the synthetic demonstration. Historical data adapters and rendering extras are excluded. The MIT licence covers the original software. Users must obtain their own market data and any permissions needed to use it.
