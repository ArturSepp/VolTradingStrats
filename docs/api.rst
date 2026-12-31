Public API
==========

*Author:* `Artur Sepp <https://github.com/ArturSepp>`__ / *First recorded:* `2026-12-27 <https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361>`__

Implemented in `VolTradingStrats <https://github.com/ArturSepp/VolTradingStrats>`__.
Software citation: `CITATION.cff <https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff>`__.

Import ``vol_trading_strats as vts``. The public entry points take prepared OCA observations. They need no network service.

Portfolio construction
----------------------

``vts.multi_leg(data, legs=..., max_entry_dte=60, exit_dte=30)`` evaluates same-expiry packages. Each ``vts.Leg`` specifies a right, a signed ratio and one selector. Use ``atm=True`` for at the money, a bounded absolute delta target, a fixed strike or an earlier one-based anchor with an offset.

.. code-block:: python

   import vol_trading_strats as vts
   from vol_trading_strats.synthetic import call_panel

   study = vts.multi_leg(
       call_panel(), legs=[vts.Leg("P", -1, atm=True), vts.Leg("C", -1, anchor=1)],
       max_entry_dte=60, exit_dte=30,
   )
   assert len(study.model_portfolio) > 0

.. autoclass:: vol_trading_strats.Leg

.. autofunction:: vol_trading_strats.multi_leg

.. autoclass:: vol_trading_strats.StrategyResults
   :members: portfolio_options, model_portfolio, contracts

.. autoclass:: vol_trading_strats.LongCallResults

   See :class:`~vol_trading_strats.StrategyResults` for the constructor, attributes and methods.

.. _strategy-presets:

Strategy presets
----------------

Presets for calls, puts, straddles, strangles, spreads, butterflies, risk reversals and iron condors delegate to this engine. An optional policy sees current candidates and returns a package identifier and multiplier or declines entry. Days to expiration (DTE) are UTC calendar days. Valid entry DTE is greater than exit DTE and at most the configured maximum. ``min_bid_ask`` is a floor on each side. Use ``min_spread`` or ``max_spread`` for width.

- ``vts.short_straddles(data)`` shorts one put and one call at the same strike and expiry.
- ``vts.risk_reversals(data)`` targets a long 25-delta call and a short 25-delta put. The target uses absolute delta. The signs specify the trades.
- ``vts.butterflies(data, body_strike=100, width=5)`` requests calls at 95, 100 and 105 with weights +1, −2 and +1. The default long call butterfly has three strikes. The QF volatility butterfly uses four legs.

For an at-the-money (ATM) reference, take the median positive finite value in the first available field at the observation and expiry. Try ``forward_price``, ``underlying_price`` (the dated forward), ``index_price``, ``spot_price``, then the contemporaneous spot close.

With ``exit_dte=0``, the selector records a whole-lot close at the first observed chain session at or after the exact expiry timestamp. It records no settlement price, exit mark or mark return. A lot stays open if observations end before expiry.

``StrategyResults`` separates grouped ``summary``, overlapping ``opportunities``, selected ``portfolio_options``, tickers in ``contracts`` and dated ``model_portfolio``. Inspect ``rejections`` for incomplete structures. Subsequent exit values are research outcomes.

.. autofunction:: vol_trading_strats.long_calls

.. autofunction:: vol_trading_strats.short_calls

.. autofunction:: vol_trading_strats.long_puts

.. autofunction:: vol_trading_strats.short_puts

.. autofunction:: vol_trading_strats.long_straddles

.. autofunction:: vol_trading_strats.short_straddles

.. autofunction:: vol_trading_strats.long_strangles

.. autofunction:: vol_trading_strats.short_strangles

.. autofunction:: vol_trading_strats.call_spreads

.. autofunction:: vol_trading_strats.put_spreads

.. autofunction:: vol_trading_strats.risk_reversals

.. autofunction:: vol_trading_strats.butterflies

.. autofunction:: vol_trading_strats.iron_condors

Account replay
--------------

``vts.validate_model_portfolio`` checks supplied decisions. ``vts.backtest_account_portfolio`` accepts a model, account specifications, settlement policy and clock. Inspect ``model_event_log`` for fills and ``account_ledger`` for NAV, funding, fees and positions. Call ``check_accounting()`` after replay.

The optional ``vts.AccountRiskPolicy(equity_stop=0.10)`` uses prior peak equity. A trigger closes live lots, unwinds the hedge and blocks future entries. Inspect ``risk_log`` and ``rejected_events``. Historical replay leaves the overlay off.

.. autodata:: vol_trading_strats.MODEL_PORTFOLIO_COLUMNS

.. autoclass:: vol_trading_strats.ModelPortfolioError

.. autofunction:: vol_trading_strats.validate_model_portfolio

.. autofunction:: vol_trading_strats.backtest_account_portfolio

.. autoclass:: vol_trading_strats.AccountSpecs
   :members: copy, validate, get_coin_usd_deposit0, get_initial_deposit_coin,
             get_initial_deposit_usd, get_trade_level_usd, get_account_description

.. autoclass:: vol_trading_strats.PnlAccounting

.. autoclass:: vol_trading_strats.PortfolioSizing

.. autoclass:: vol_trading_strats.DeltaType

.. autoclass:: vol_trading_strats.DeltaHedging

.. autoclass:: vol_trading_strats.OptionSettlementPolicy
   :members: uses_cash_accounting, uses_contract_size, uses_cash_intrinsic_settlement

.. autoclass:: vol_trading_strats.AccountRiskPolicy

.. autoclass:: vol_trading_strats.ReportData
   :members: check_accounting, get_strategy_id, get_accounting_currency,
             get_strategy_account_description, get_underlying_ticker,
             get_account_portfolio_history_log, get_coin_base_pnl, get_usd_base_pnl,
             get_navs_coin, get_navs_usd, get_usd_nav_vol, get_position_delta_exposures,
             get_spot_price, get_funding_costs, get_delta_tr_costs, get_portfolio_report_df,
             get_spot_position_units, get_portfolio_risk, get_nav_with_risk,
             get_added_contracts_oi_participation, get_added_contracts_roll_apr

Inverse orders and replay
-------------------------

Call ``orders, legs = vts.inverse_orders(data, model_portfolio)`` with the decision panel. Each entry must resolve to one quote per contract. Each roll has one later expiry. Leg identities and signed allocations must stay fixed. Closes must match the exact expiry, so the adapter rejects a delayed close even when the selector can record it. Only the last roll may omit all its closes. Invalid instructions raise ``vts.ModelPortfolioError`` with the affected rows in ``rejections``.

Pass the full hourly market, dated orders and ``books={"Short Straddle": legs}`` to ``vts.backtest_inverse``. Adjacent rolls must meet exactly. The ledger can settle the selector's final open lot if the expiry index is available. If the market ends earlier, use ``liquidate=False``. Check the result with ``ledger.check()``.

``vts.FLOWS`` names the seven signed cash flows, and ``vts.Ledger`` exposes ``hourly``, ``rolls``, ``positions`` and ``check()``.

The first four ``vts.Costs`` arguments select fill, fee base, premium rate and hedge rate. The keyword-only ``underlying_rate=0.0`` and ``delivery_rate=0.0`` add entry and expiry charges per net underlying unit. ``premium_cap=None`` disables both caps. With a cap, each charge uses its own price. At a shared hour the hourly option fee combines delivery on the old roll with entry on the new one. See :doc:`theory` for both formulas, :doc:`schema` for units and :doc:`qf` for the predetermined example.

.. autofunction:: vol_trading_strats.inverse_orders

.. autofunction:: vol_trading_strats.backtest_inverse

.. autoclass:: vol_trading_strats.Price

.. autoclass:: vol_trading_strats.Costs
   :members: option, perpetual

.. autoclass:: vol_trading_strats.Funding

.. autodata:: vol_trading_strats.FLOWS

.. autoclass:: vol_trading_strats.Ledger
   :members: check

Synthetic markets
-----------------

These deterministic generators serve the lessons and tests and sit outside ``vts.__all__``.

.. autofunction:: vol_trading_strats.synthetic.call_panel

.. autofunction:: vol_trading_strats.synthetic.inverse_panel

.. autofunction:: vol_trading_strats.synthetic.inverse_quote

.. autofunction:: vol_trading_strats.synthetic.inverse_random_panel
