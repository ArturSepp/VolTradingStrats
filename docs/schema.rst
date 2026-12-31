Input and output schema
=======================

*Author:* `Artur Sepp <https://github.com/ArturSepp>`__ / *First recorded:* `2026-12-27 <https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361>`__

Implemented in `VolTradingStrats <https://github.com/ArturSepp/VolTradingStrats>`__.
Software citation: `CITATION.cff <https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff>`__.

Supply a single underlying in an OCA panel. Use unique timezone-aware quote timestamps and tickers. Keep expiry, right and strike fixed for each ticker. A source timestamp later than the observation invalidates an entry.

Option and hedge observations
-----------------------------

Selection
~~~~~~~~~

The USD quickstart selects calls by absolute delta from these nine columns. No spot column is needed for this rule.

.. list-table::
   :header-rows: 1
   :widths: 26 21 24 29

   * - Column
     - Meaning
     - Unit or convention
     - When read
   * - ``chain_ts.exchange_time``
     - Quote observation
     - Time-zone-aware, converted to UTC
     - Group sessions and check quote times.
   * - ``chain_ts.expiry``
     - Contract expiry
     - Time-zone-aware, converted to UTC
     - Count calendar days to expiry and schedule closes.
   * - ``chain_ts.contract``
     - Option ticker
     - Nonempty, unique per session
     - Identify each candidate and its later marks.
   * - ``chain_ts.optiontype``
     - Option right
     - C for call, P for put
     - Filter eligible legs.
   * - ``chain_ts.strike``
     - Exercise price
     - USD per underlying unit here
     - Check identity and rank strike-based legs.
   * - ``chain_ts.delta``
     - Signed option delta
     - Dimensionless
     - Check eligibility and rank distance to the target magnitude.
   * - ``chain_ts.bid_price``
     - Best bid
     - Native premium per unit
     - Check the strict price floor and spread at entry.
   * - ``chain_ts.ask_price``
     - Best ask
     - Same unit as the bid
     - Check the floor and reject crossed quotes at entry.
   * - ``chain_ts.mark_price``
     - Valuation premium
     - Same unit as the bid
     - Check the entry mark and measure the return on a marked exit.

Specify a dated forward or an observed index or spot for at-the-money selection. Use native premium units consistently. Economic exposure depends on the settlement multiplier.

Use the median of positive finite values in the first available ATM field at the session and expiry. The order is ``forward_price``, ``underlying_price``, ``index_price``, ``spot_price``, then the contemporaneous spot close. The first two fields are dated forwards. A supplied ``source_time`` must be time-zone-aware and no later than ``exchange_time``.

The general account example uses USD index options with business-day marks at 23:00 UTC. Set the applicable contract multiplier and settlement policy. The inverse replay uses coin premiums per underlying unit and a perpetual market with a separate hourly clock.

General account replay
~~~~~~~~~~~~~~~~~~~~~~

Replay the quickstart model with ``US_INDEX_OPTION_MARK``, USD 100,000 initially, USD 10,000 per trade and no hedge. The table covers replay of an existing log. Selection still needs both sides of the quote.

.. list-table::
   :header-rows: 1
   :widths: 26 21 24 29

   * - Column
     - Meaning
     - Unit or convention
     - When read
   * - ``chain_ts.exchange_time``
     - Quote observation
     - Business days at 23:00 UTC
     - Align events and open lots to each session.
   * - ``chain_ts.expiry``
     - Contract expiry
     - Time-zone-aware timestamp
     - Check the opening expiry and require a close before expiry.
   * - ``chain_ts.contract``
     - Option ticker
     - Exact model identifier
     - Resolve quotes at each event and valuation.
   * - ``chain_ts.optiontype``
     - Option right
     - C or P
     - Record the lot at entry.
   * - ``chain_ts.strike``
     - Exercise price
     - USD per underlying unit
     - Record the lot at entry.
   * - ``chain_ts.delta``
     - Signed marked delta
     - Underlying units per option unit
     - Aggregate exposure on open positions.
   * - ``chain_ts.bid_price``
     - Sale price
     - USD per unit
     - Optional for mark fills. Read for sales with bid/ask execution.
   * - ``chain_ts.ask_price``
     - Purchase price
     - USD per unit
     - Optional for mark fills. Read for purchases with bid/ask execution.
   * - ``chain_ts.mark_price``
     - Valuation premium
     - USD per unit
     - Price mark fills and revalue positions.
   * - ``chain_ts.contract_size``
     - Contract multiplier
     - Underlying units per contract, 100 here
     - Scale position values and sensitivities.
   * - ``chain_ts.usd_multiplier``
     - Premium conversion
     - USD per native currency unit, 1 here
     - Convert marks to USD.
   * - ``chain_ts.forward_price``
     - Dated forward
     - USD per underlying unit
     - Read with marked delta at valuation.
   * - ``chain_ts.theta``
     - Time decay
     - USD per unit per year in this panel
     - Aggregate open-lot risk.
   * - ``chain_ts.gamma``
     - Undiscounted forward gamma
     - Change in delta per USD of forward
     - Aggregate open-lot risk.
   * - ``chain_ts.vega``
     - Volatility sensitivity
     - USD per unit per 1.0 change in decimal volatility
     - Aggregate open-lot risk.
   * - ``spot_data.close``
     - Index close
     - USD per unit on the session index
     - Align the spot series to the account clock.

Inverse ledger
~~~~~~~~~~~~~~

Lesson 5 supplies dated orders and signed leg weights to ``backtest_inverse``. For the 3.5 bp case, the option fill uses the mark and the fee cap uses the quoted midpoint. The hedge panel uses a contiguous hourly UTC index. Prices below refer to USD per coin unless the row gives another unit.

.. list-table::
   :header-rows: 1
   :widths: 26 21 24 29

   * - Column
     - Meaning
     - Unit or convention
     - When read
   * - ``chain_ts.exchange_time``
     - Option observation
     - Hourly UTC
     - Join each active hour and contract, excluding exact expiry.
   * - ``chain_ts.expiry``
     - Maturity
     - UTC timestamp
     - Match every active quote to the roll expiry.
   * - ``chain_ts.contract``
     - Option ticker
     - Unique per quote time
     - Resolve the ordered legs and net duplicate tickers.
   * - ``chain_ts.optiontype``
     - Option right
     - C or P
     - Use the entry right for intrinsic settlement.
   * - ``chain_ts.strike``
     - Exercise price
     - USD per coin
     - Use the entry strike at expiry.
   * - ``chain_ts.delta``
     - Signed forward delta
     - Dimensionless
     - Compute the hourly hedge target.
   * - ``chain_ts.bid_price``
     - Option bid
     - Coin per underlying unit
     - Read at entry for fills and the fee base.
   * - ``chain_ts.ask_price``
     - Option ask
     - Coin per underlying unit
     - Read at entry for fills and the fee base.
   * - ``chain_ts.mark_price``
     - Option mark
     - Coin per underlying unit
     - Fill at entry, revalue and compute the hedge before expiry.
   * - ``chain_ts.source_time``
     - Feed observation
     - UTC, no later than the quote
     - Check every active quote and record the entry source.
   * - ``chain_ts.underlying_price``
     - Dated option forward
     - Positive USD per coin
     - Scale the hedge target each active hour.
   * - ``chain_ts.estimated``
     - Estimated option quote
     - Boolean
     - Count affected hours in each roll.
   * - ``spot_data.index_price``
     - Underlying index
     - Positive USD per coin
     - Check the price path and settle intrinsic at expiry.
   * - ``spot_data.mark_price``
     - Perpetual mark
     - Positive USD per coin
     - Size and revalue the hourly hedge.
   * - ``spot_data.last_price``
     - Perpetual trade price
     - Positive USD per coin
     - Price hedge executions including final liquidation.
   * - ``spot_data.fund``
     - Accrued hourly funding
     - Signed decimal, positive debits longs
     - Supply a seed and charge the end target each hour, zero target at expiry.
   * - ``spot_data.funding_proxy``
     - Proxy funding flag
     - Boolean
     - Count proxy intervals after entry through the roll end.

Model events
------------

.. list-table::
   :header-rows: 1
   :widths: 28 72

   * - Column
     - Contract
   * - timestamp
     - UTC decision on an observed session
   * - log_type_model
     - add or close, with closes first at a shared timestamp
   * - trade_id
     - Unique lot identifier, repeated on close
   * - contract
     - Exact quoted option ticker
   * - allocated_size
     - Signed allocation, repeated with the same sign and magnitude on close

Use ``vts.MODEL_PORTFOLIO_COLUMNS`` for column order. A close consumes the full lot. Repeated tickers can have separate lot IDs. Account sizing maps allocations to contracts. Keep model events distinct from the account's execution records.

From weekly decisions to hourly observations
---------------------------------------------

With ``exit_dte=0`` the selector closes at the first chain observation at or after exact expiry. Closes precede new additions at that timestamp. Layer 1 supplies no settlement values. In lesson five the Friday chain stops after the final entry. Of 59 selected packages, 58 close in the log and the last stays open.

``vts.inverse_orders`` ignores hold snapshots. It resolves expiry from the opening quote. Each output row contains UTC ``entry``, ``expiry`` and the selected contract for each leg. Explicit ``leg_id`` values determine column names, otherwise use ``leg1``, ``leg2`` and so on in declared order. The second return value maps these names to signed relative weights. Require one expiry per roll, stable weights and explicit closes at expiry. Only the final roll may omit the entire close.

The inverse ledger needs contiguous rolls and an uninterrupted hourly UTC index. In the option chain, ``underlying_price`` is the dated forward. Supply ``source_time``, ``estimated``, coin marks, deltas and the bid and ask needed by the execution rules. The hedge panel uses ``index_price`` for settlement, ``mark_price`` for perpetual valuation, ``last_price`` for execution and ``fund`` for signed decimal hourly funding. The final index observation settles the last lot even without an expired option quote. A partial terminal roll requires ``liquidate=False``.

``positions.fee`` contains entry fees only. The hourly ``option_fee`` at a shared observation combines outgoing delivery and incoming entry. Each roll includes its own charges. All signed flows and NAV use the account currency. See :doc:`theory` for ``underlying_rate``, ``delivery_rate`` and ``premium_cap``.
