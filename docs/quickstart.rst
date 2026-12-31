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
