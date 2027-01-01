VolTradingStrats
================

*Author:* `Artur Sepp <https://github.com/ArturSepp>`__ / *First recorded:* `2026-12-27 <https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361>`__

Implemented in `VolTradingStrats <https://github.com/ArturSepp/VolTradingStrats>`__.
Software citation: `CITATION.cff <https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff>`__.

Install with ``python -m pip install vol-trading-strats``. The package requires Python 3.12 or later. The lessons come with the source checkout.

VolTradingStrats backtests volatility trading strategies with options: point-in-time contract selection, delta-hedged account replay, and P&L attribution to options, hedges, costs and funding. Write a strategy once as a dated list of option trades. Replay that list in an account with stated sizing, settlement, hedging and cost conventions.

Start with a weekly inverse straddle hedged hourly with a perpetual. Keep the contracts fixed across scenarios and trace the effect of fees, hedge execution and funding on NAV.

Inverse replay requires contiguous rolls, one expiry per roll and stable signed leg weights. The hourly market contains inverse option premiums in coin, an index and a perpetual hedge. The general account uses its own quote and settlement conventions and a five-column model log. Its columns are ``timestamp``, ``log_type_model``, ``trade_id``, ``contract``, ``allocated_size``.

Replay a weekly inverse straddle
--------------------------------

From the source checkout, run ``python examples/inverse_straddles.py``. The twelve tutorials and synthetic study accompany the source. The wheel contains the library.

The account starts with one coin on 5 January 2024 at 08:00 UTC. The first week seeds net asset value (NAV). Observe the chain on Fridays and replay the positions hourly through 28 February 2025 at 08:00 UTC. Annualised realised volatility is 54.8790% over all 10,080 hourly log returns, against 55% implied.

.. figure:: _static/inverse_straddles_flows.png
   :alt: Top: hourly coin NAV ends at 1.015 with zero explicit fees and at 0.896, 0.805 and 0.743 with hedge fees of 1.5, 3.5 and 5 bp. Bottom: the seven signed flows at 3.5 bp. The perpetual gain of 0.174 coin exceeds the option loss of 0.160 coin. Hedge fees of 0.169 coin and option fees of 0.040 coin produce the net loss.

   One synthetic path, seed 0. Each paid case fills options at mark and charges 3 basis points (bp) at entry and 1.5 bp on in-the-money delivery. The 12.5% caps use midpoint premium at entry and intrinsic value at expiry. Only the perpetual hedge fee varies between the paid cases. The bars show the seven signed flows at 3.5 bp. Regenerate with ``python -m tools.figures`` using the calculation in ``examples/inverse_straddles.py``.

.. literalinclude:: ../README.md
   :language: python
   :start-at: from option_chain_analytics import OptionsDataDFs
   :end-before: ```

.. literalinclude:: ../README.md
   :language: text
   :start-at: 59 rolls | first trade
   :end-before: ```

The seven signed flows reduce NAV by 0.194929020 coin at 3.5 bp. Hedge fees account for 0.168796027 coin of that debit. The zero-explicit-fee path retains trading at the perpetual's last price and hourly funding. Use the three paid paths to isolate the hedge rate. Each account resizes at its own NAV. See :doc:`theory` for the two option charges and :doc:`limitations` for the dated assumptions.

When does a positive spread lose money?
---------------------------------------

In :doc:`lesson 6 <quickstart>`, annualised entry IV exceeded subsequent
realised volatility in 26 of 59 simulated weeks. At a 3.5 bp perpetual fee,
the short straddle lost coin in 17 of those weeks. Each weekly spread becomes observable at expiry.
See :doc:`theory` for the May 2024 example and its seven signed flows.

In :doc:`lesson 7 <quickstart>`, a risk reversal buys one call and sells one
put. Raising call IV by two points and reducing put IV by two made the pair
more expensive. Compare the entry premium and the hedged coin return on the
same 59 simulated weeks.

In :doc:`lesson 8 <quickstart>`, the call and put wings each cost more when
their IV rises from 55% to 57%. The initial credit falls even though the
risk reversal stays at zero. Compare all three trades at the same hedge fee.

Strategy guide
--------------

Exposures can overlap. See :ref:`strategy-presets` for the signed legs and selectors.

**How does hedged profit and loss vary with the index path and costs?**
   ``vts.short_straddles`` sells a put and a call at the same strike. The fifth tutorial measures volatility exposure after hourly hedging.

**How do the two wings compare?**
   ``vts.risk_reversals`` buys a 25-delta call and sells a 25-delta put by default. Relative wing prices reflect skew. The position retains directional exposure.

**How does the payoff bend around the centre?**
   ``vts.butterflies`` defaults to equally spaced calls with weights +1, −2, +1. Before premiums the piecewise linear payoff peaks at the centre and returns to zero at the upper wing. The Quantitative Finance (QF) volatility butterfly has four legs.

The same decisions under two accounts
-------------------------------------

In :download:`lesson 3 <../examples/replay_portfolio.py>`, both accounts start at USD 100,000 and replay the same six instructions without hedging. Constant trade levels of USD 10,000 and USD 20,000 yield final NAVs of USD 99,862.25 and USD 99,724.50. See the sizing figure in :doc:`quickstart`.

In :download:`lesson 9 <../examples/account_sizing.py>`, a loss on a weekly
BTC straddle reduces the next position when the account sizes from its
current balance. Compare fixed and NAV sizing in coin and USD on the same
synthetic Friday observations in :doc:`quickstart`.

In :download:`lesson 10 <../examples/delta_hedge.py>`, follow a simulated
inverse call to expiry. Compare hourly option and perpetual P&L in BTC
before and after funding and fees. See :doc:`quickstart` for the timing.

In :download:`lesson 11 <../examples/portfolio_rolls.py>`, inspect the
simulated Friday ladder before and after each roll. Two lots in the same
option can have different closing dates. See :doc:`quickstart` for the
allocation and the corresponding BTC quantities.

In :download:`lesson 12 <../examples/perp_vs_futures.py>`, compare the
funding paid on a long BTC hedge over the previous day with the current
basis of each live future. See :doc:`quickstart` for the hourly alignment
and optional local inputs.

Build a model portfolio
-----------------------

Select calls near 0.30 delta with ``vts.long_calls`` or specify the call directly with ``vts.multi_leg``. Both produce three calls and six instructions on the example panel. Only dated decisions enter the account. The :doc:`api` shows how to link strikes.

When to use something else
--------------------------

- For equity option screening with entry signals, profit targets and stop-losses, see `Optopsy <https://github.com/goldspanlabs/optopsy>`_.
- For equity portfolios with option overlays and a Rust engine, see `options_portfolio_backtester <https://github.com/lambdaclass/options_portfolio_backtester>`_.
- For daily index and single-stock option strategies with an ORATS data pipeline, volatility forecasting and Reg T margin, see `volatility-trading <https://github.com/anthonymakarewicz/volatility-trading>`_.
- For configurable backtest liquidation or live Deribit connectivity, see NautilusTrader’s `simulated liquidation <https://nautilustrader.io/docs/rust-api-latest/nautilus_backtest/config/struct.SimulatedVenueConfigBuilder.html>`_ and `Deribit integration <https://nautilustrader.io/docs/latest/integrations/deribit/>`_.

.. toctree::
   :maxdepth: 1
   :caption: Use the library

   quickstart
   api
   schema
   theory
   qf
   limitations
   troubleshooting
