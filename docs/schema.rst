Input and output schema
=======================

*Author:* `Artur Sepp <https://github.com/ArturSepp>`__ / *First recorded:* `2026-12-27 <https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361>`__

Implemented in `VolTradingStrats <https://github.com/ArturSepp/VolTradingStrats>`__.
Software citation: `CITATION.cff <https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff>`__.

Supply a single underlying in an OCA panel. Use unique timezone-aware quote timestamps and tickers. Keep expiry, right and strike fixed for each ticker. A source timestamp later than the observation invalidates an entry.

Option and hedge observations
-----------------------------

The selector uses ``exchange_time``, ``expiry``, ``contract``, ``optiontype`` (C or P), ``strike``, signed ``delta``, ``bid_price``, ``ask_price`` and ``mark_price``. Specify a dated forward or an observed index or spot for at-the-money selection. Use native premium units consistently. Economic exposure depends on the settlement multiplier.

Use the median of positive finite values in the first available ATM field at the session and expiry. The order is ``forward_price``, ``underlying_price``, ``index_price``, ``spot_price``, then the contemporaneous spot close. The first two fields are dated forwards. A supplied ``source_time`` must be time-zone-aware and no later than ``exchange_time``.

The general account example uses USD index options with business-day marks at 23:00 UTC. Set the applicable contract multiplier and settlement policy. The inverse replay uses coin premiums per underlying unit and a perpetual market with a separate hourly clock.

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
