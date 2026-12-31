Installation and first portfolio
================================

*Author:* `Artur Sepp <https://github.com/ArturSepp>`__ / *First recorded:* `2026-12-27 <https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361>`__

Implemented in `VolTradingStrats <https://github.com/ArturSepp/VolTradingStrats>`__.
Software citation: `CITATION.cff <https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff>`__.

Run these commands in the source root with a dedicated Python 3.12 environment. Keep its interpreter outside the repository. The development wheel includes the library alone. Tutorials and the synthetic study come with the source.

.. code-block:: console

   $ python -m pip install .
   $ python examples/first_success.py
   $ python examples/multi_leg.py
   $ python examples/replay_portfolio.py
   $ python examples/execution_sensitivity.py
   $ python examples/inverse_straddles.py
   $ python examples/volatility_risk_premium.py
   $ python examples/skew_risk_premium.py
   $ python examples/convexity_risk_premium.py
   $ python examples/account_sizing.py
   $ python examples/delta_hedge.py
   $ python examples/portfolio_rolls.py
   $ python examples/perp_vs_futures.py

From quotes to instructions
----------------------------

.. code-block:: python

   import vol_trading_strats as vts
   from vol_trading_strats.synthetic import call_panel

   panel = call_panel()
   research = vts.long_calls(
       panel, max_entry_dte=60, exit_dte=30, dte_interval=7,
       leg1_delta={"min": 0.20, "target": 0.30, "max": 0.40},
       min_bid_ask=0.10,
   )
   model = research.model_portfolio
   assert len(research.opportunities) == 98
   assert len(model) == 6

The OptionChainAnalytics (OCA) generator supplies a deterministic index panel. The first observation seeds the account. The selector chooses the longest eligible expiry while flat. Three calls qualify for this schedule.

Replay the same decisions
-------------------------

.. code-block:: python

   account = vts.backtest_account_portfolio(
       panel, model_portfolio=model,
       account_specs=vts.AccountSpecs(
           initial_deposit_usd=100_000.0, trade_level_usd=10_000.0,
           portfolio_sizing=vts.PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
           delta_hedging=vts.DeltaHedging.NONE,
       ),
       settlement_policy=vts.OptionSettlementPolicy.US_INDEX_OPTION_MARK,
       account_portfolio_event_freq="B", hour_offset=23,
   )
   account.check_accounting()
   assert round(account.account_ledger.nav.iloc[-1], 2) == 99_862.25

The final net asset value (NAV) is in dollars. The independent schedule in ``examples/replay_portfolio.py`` produces the same account path.

.. figure:: _static/size.png
   :alt: Doubling the simulated call position doubles dollar profit and loss at every observation.

   On these three synthetic index calls, increasing the constant trade level from USD 10,000 to USD 20,000 doubles dollar profit and loss. Both accounts start at USD 100,000 with no hedge. Regenerate with ``python -m tools.figures`` using ``examples/replay_portfolio.py``.

For a different clock, run the fifth tutorial. It selects weekly inverse straddles on Fridays at 08:00 UTC and replays the same orders on hourly observations of options and a perpetual. See :doc:`schema` for the inputs to each account.

Compare a weekly spread with a trading return
---------------------------------------------

Run lesson 6 with both :download:`the script <../examples/volatility_risk_premium.py>`
and :download:`its helper <../examples/_risk_premium.py>` in the same directory.
From the source root, import ``calculate`` from ``examples.volatility_risk_premium``
to obtain the roll table and counts by fee case.

The first listing seeds selection. For each of the 59 trades, compare the entry
IV with realised volatility over the following 168 hours. A positive spread
means IV exceeded subsequent volatility. Of 26 such trades, 5 lost coin with
zero explicit fees. The paid cases had 10, 17 and 20 losses as the perpetual
fee rose from 1.5 to 3.5 to 5 bp. Only those three cases hold option fees
fixed. See :doc:`theory` for the effect of the hedge.

Compare a risk reversal with its hedged return
----------------------------------------------

Run :download:`lesson 7 <../examples/skew_risk_premium.py>` with the same helper.
Call ``examples.skew_risk_premium.calculate()`` to obtain the chain observations,
the weekly accounts and the compounded results. Read the actual expiry first.
On 5 January 2026 at 21:00 UTC, the 7 and 14 day minima selected maturities
11 and 18 days away in the simulated OptionChainAnalytics (OCA) history.

The separate trading simulation fixes the Friday 08:00 UTC clock and the index
path. At the first entry on 12 January 2024 the call and put strikes were
106.44331 and 96.30585 index points. With richer calls the deltas were
+0.2857 and −0.2269. Annual IVs of 57% and 53% gave +4 volatility points
and a slope of +0.3997 in decimal IV per unit of log strike. The long pair
cost 0.0035121 coin for one underlying unit per contract.

At a 3.5 bp perpetual fee the compound coin return over 59 weeks was −23.40%
with richer calls, −15.20% on the flat smile and −6.18% with richer puts.
The reverse trade paid fees as well. See :doc:`theory` for the cash flows
and :doc:`limitations` for what this experiment can establish.

Buy both wings and hedge the net position
-----------------------------------------

Run :download:`lesson 8 <../examples/convexity_risk_premium.py>` with the same
helper. Call ``examples.convexity_risk_premium.calculate()`` for the weekly
flows, fee-case totals and the comparison of the last three lessons.

From 12 to 19 January 2024 at 08:00 UTC, the simulated trade held one put
at 96.30585 and one call at 106.44331. It sold one put and one call at
101.37458. All strikes are in index points. When both wing IVs rose from
55% to 57%, the wing deltas moved from −0.2343 and +0.2778 to −0.2414 and
+0.2857. ATM IV stayed at 55%. The signed premium moved from −0.0373161
to −0.0355241 coin. The trade received less credit for the same payoff.

At a 3.5 bp perpetual fee, the flat case lost 14.234% in coin over 59 weeks.
With richer wings it lost 22.615%. Repricing changes the hedge as well as
the opening premium. See :doc:`theory` for the payoff and :doc:`limitations`
for the limits of the comparison.

Size weekly straddles in coin or dollars
----------------------------------------

Run :download:`lesson 9 <../examples/account_sizing.py>` on its own. Each
leg of a weekly synthetic BTC straddle sells half the sizing base. Both
accounts funded in coin start with 1 BTC. The two USD accounts start with
USD 100 at the same spot. Mark fills incur a fee of 0.5% of entry premium.
There is no hedge. The script holds only the next Friday's expiry.

When spot reaches USD 120 on 12 January 2024 at 08:00 UTC, the previous
short pair settles at a loss. The fixed USD account sells 0.416667 BTC
per leg. Sizing from the remaining USD balance reduces that to 0.388739 BTC.
Both legs use the same balance before the new fees.

Call ``examples.account_sizing.calculate()`` to inspect the decisions, fills,
wealth at each Friday's spot and simple returns. For a local study pass
an observed OCA history with matched provenance and expiry marks. The
standard prior-print cache only provides estimates before expiry. See the
:download:`example guide <../examples/README.md>` for the required observations.

Follow the hedge through expiry
-------------------------------

Run :download:`lesson 10 <../examples/delta_hedge.py>` offline. It compares
one long and one short inverse BTC call with and without hourly hedging.
Each account starts with 1 BTC. The zero-cost comparison excludes fees
and funding. The paid case uses signed hourly funding, 0.5% of the entry
premium and 3.5 basis points on hedge turnover including the last close.

At 05:00 UTC on 12 January 2024 the simulated long call gained 0.0146566 BTC
over the prior hour. The hedge held since 04:00 lost 0.0092385 BTC.
The option is nonlinear and the perpetual price can diverge from spot.
Rebalancing at 05:00 changes the next hour's exposure.

Call ``examples.delta_hedge.calculate()`` to inspect the hourly flows, executed
lots and totals. To use observed OCA inputs, pass the history and a named
call with a full hourly clock, realised funding and a terminal mark. See
the :download:`local input example <../examples/README.md>`.

Trace a weekly roll
-------------------

Run :download:`lesson 11 <../examples/portfolio_rolls.py>` offline. At each
Friday 08:00 UTC fixing the simulated account sells the put and call nearest
spot at each Friday expiry through one calendar month. Each right receives
25% of a fixed 2 BTC trading level. Four expiries give a signed allocation
of −0.0625 per leg and a position of −0.125 BTC.

Call ``examples.portfolio_rolls.calculate()`` and compare ``before``, ``model``
and ``after`` by trade ID. At expiry or after two weeks, whichever comes
first, a close repeats the original allocation. Compare ``fills`` for the
actual quantities. See the :download:`example guide <../examples/README.md>`
for an optional local OCA replay and its coverage requirements.

Compare perpetual funding and futures basis
-------------------------------------------

Run :download:`lesson 12 <../examples/perp_vs_futures.py>` offline.
A book with negative option delta can use a long hedge. Positive hourly
funding debits the perpetual holder. At 00:00 UTC on 9 January 2024 the
simulated long hedge paid 4.2437% annualised over the last 24 hours.
The 12 January future then quoted a 6% annualised premium. At 08:00 UTC
on 12 January that contract expires and the 26 January future becomes
the nearest live maturity.

Call ``examples.perp_vs_futures.calculate()`` for the unrounded hourly
funding, basis by maturity and daily observations. The futures quote
describes the spread at the observation time. Realised hedge P&L also
depends on later prices, hedge quantities, execution and rolls. The
:download:`example guide <../examples/README.md>` explains how to replay
matching OCA response files and align hourly candles by their close.
