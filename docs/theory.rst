From model weights to account P&L
=================================

Author `Artur Sepp <https://github.com/ArturSepp>`_ · :download:`Repository guide <../README.md>` · :download:`CITATION.cff <../CITATION.cff>`

A model specifies positions. An account converts those positions to quantities and records cash flows.

Overview
--------

Compare two fills on the same option basket by holding the dated portfolio fixed.

Inputs, notation, and assumptions
---------------------------------

Let :math:`q` be the signed quantity in underlying units after netting by contract and book. Let :math:`m`, :math:`f` and :math:`P` denote entry mark, fill and fee-base premium in coin per unit. Let :math:`S` be the expiry index and :math:`K` the strike in the same quote currency. Set :math:`s=1` for calls and :math:`s=-1` for puts.

Use :math:`p` for the proportional premium rate and :math:`u,d` for the respective per-unit entry and delivery rates. All are nonnegative decimals. The optional cap fraction :math:`a` lies in :math:`(0,1]`. Hedge exposure is positive when long.

Methodology
-----------

In lesson five, ``exit_dte=0`` holds the package to settlement. For at-the-money selection prefer the explicit forward, then the dated underlying forward, the index, spot and finally the contemporaneous spot close. Translate weekly decisions once with ``vts.inverse_orders``. The hourly ledger settles at the expiry index, including the last open lot if the index reaches its expiry.

Define coin intrinsic and the cap function. With no cap, use :math:`c(r,x)=r`.

.. math::

   I = \frac{\max(s(S-K),0)}{S}, \qquad c(r,x) = \min(r,a x).

The signed entry and delivery charges in coin are

.. math::

   F_{\mathrm{entry}} = -|q|\,[pP+c(u,P)], \qquad
   F_{\mathrm{delivery}} = -|q|\,c(d,I)\,\mathbf{1}_{\{\mathrm{expired},\ I>0\}}.

In ``vts.Costs``, ``underlying_rate`` sets :math:`u`, ``delivery_rate`` sets :math:`d` and ``premium_cap`` sets :math:`a`. The two rates default to zero and the cap defaults to ``None``. The premium charge remains uncapped. Entry profit and loss equals :math:`q(m-f)+F_{\mathrm{entry}}`. The hedge fee applies to absolute net perpetual turnover. A USD account converts each fee at the index when it posts.

At a shared hour, post funding on the outgoing hedge. A positive funding rate debits a long hedge. Settle gross option intrinsic and deduct delivery before sizing the incoming position. Post its entry charge and trade one net hedge adjustment. Hourly ``option_fee`` combines the two charges. Attribute delivery to the outgoing roll and entry to the incoming roll. Positions carry only entry fees. A completed expiry incurs any applicable delivery fee even if the hedge stays open. An unfinished final roll pays no delivery.

Add signed option change, entry versus mark, option fee, perpetual change, execution versus mark, hedge fee and funding to opening equity to recover closing NAV.

Worked example
--------------

.. figure:: _static/fills.png
   :alt: First synthetic entry costs rise from 3.11 basis points at mark to 27.40 at bid.

   Selling at bid costs 24.29 additional basis points of starting equity on this first synthetic entry. Both explicit charges remain fixed across the three fills. Regenerate with ``python -m tools.figures`` using lesson four.

For a separate entry example, take one short underlying unit, a zero premium rate, a 0.0003 underlying rate and a 12.5% cap. A premium of 0.001 coin gives an entry fee of −0.000125 coin. With a 0.00015 delivery rate and 0.01 coin of intrinsic at expiry, delivery costs another 0.00015 coin.

Weekly volatility and a hedged return
-------------------------------------

Lesson six uses the same simulated path as lesson five. At 08:00 UTC each
Friday, sell one put and one call per opening coin at a common ATM strike.
Each contract represents one underlying unit. Quote the inverse premium in
coin per unit and settle intrinsic value at the next Friday's index.
The fixture supplies the annual pricing volatility on each ticket.

Let :math:`A` be the mean of the two entry IVs. The 169 hourly index levels
from entry through settlement give 168 returns :math:`r_i=\ln(S_i/S_{i-1})`.
At expiry compute the annualised sample volatility and spread

.. math::

   R = \sqrt{\frac{8760}{167}\sum_{i=1}^{168}(r_i-\bar r)^2},
   \qquad D = A - R.

Both volatilities are annual decimals. Multiplying :math:`D` by 100 gives
volatility points. The first seed week enters lesson five's full-path
statistic but contributes no trade here. Settlement closes one interval
and supplies the starting level of the next. Use the separate roll records
to avoid counting the shared hour twice.

From 3 to 10 May 2024 the strike was 54.369782 index points. Annual IV of
55.000% exceeded realised volatility of 54.409% by 0.591 volatility points.
The 3.5 bp perpetual fee case produced these signed changes in coin.

.. list-table::
   :header-rows: 1

   * - Flow
     - Coin
   * - Options through settlement
     - +0.050935980
   * - Entry fill versus mark
     - 0.000000000
   * - Option fees
     - −0.000705104
   * - Perpetual P&L
     - −0.052766268
   * - Hedge execution
     - +0.000039984
   * - Hedge fees
     - −0.003433564
   * - Funding
     - −0.000721434

Opening NAV of 0.940138800 coin fell to 0.933488394 coin, a simple return
of −0.7074%. Each hourly price move earns or loses money on the previous
hedge. The position varies with the path, so a sample standard deviation
alone cannot determine the trading result. Trading at the last price instead
of the mark helped slightly here. Turnover fees and funding reduced NAV.
Positive funding debits a long end target. The expiring target is flat.

Implementation in vol_trading_strats
------------------------------------

Run ``python examples/execution_sensitivity.py``. The OCA panel has 60 weekly rolls. Premium fees equal 0.5% of midpoint and hedge fees equal 5 basis points of net turnover. Each account resizes at the next roll.

Interpretation and limitations
------------------------------

The first-trade comparison isolates execution. Subsequent exposure changes with compounded equity. Simulated quotes provide no estimate of attainable market liquidity.

See also
--------

:doc:`schema` and :doc:`qf`.

References
----------

The inverse option context comes from `Lucic and Sepp (2024) <https://doi.org/10.1080/14697688.2024.2364804>`_. The fee and execution scenarios here are software examples. See the citation file above.
