From model weights to account P&L
=================================

*Author:* `Artur Sepp <https://github.com/ArturSepp>`__ / *First recorded:* `2026-12-27 <https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361>`__

Implemented in `VolTradingStrats <https://github.com/ArturSepp/VolTradingStrats>`__.
Software citation: `CITATION.cff <https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff>`__.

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

Risk reversal and log-strike slope
------------------------------------

Lesson seven targets a call delta of +0.25 and a put delta of −0.25.
Use the annual decimal IV at each selected strike on the same expiry.
For call strike :math:`K_C` above put strike :math:`K_P`, the quote and
slope are

.. math::

   RR = \sigma_C - \sigma_P, \qquad
   b = \frac{RR}{\ln(K_C/K_P)}.

A positive :math:`100 RR` means the call is richer in volatility points.
The slope measures decimal IV per unit of log strike. The separate OCA
history selects the earliest expiry meeting each minimum tenor. It supplies
no prices for the trading simulation.

In the weekly experiment let :math:`K_0` be the index at issue. Set
:math:`x=(K/K_0-1)/0.05` and price both rights at :math:`0.55+s x`, with
:math:`s` equal to zero, +0.02 or −0.02. Each hourly quote uses its dated
forward and remaining hours divided by 8,760 for time in years. The selected
strikes are 95% and 105% of the central strike across all three cases.
Repricing changes both the initial mark and the hedge through time.

The long pair buys a call and sells a put per opening coin. Its debit is
the call mark less the put mark, in coin per pair. At the next Friday's
08:00 UTC settlement the signed payoff per pair is

.. math::

   \frac{\max(S_T-K_C,0)-\max(K_P-S_T,0)}{S_T}.

Subtract the debit once to get the option contribution. Add the hourly
perpetual result, execution, funding and fees to obtain the net change
in coin. The hedge trade at a shared boundary nets the outgoing hedge
against the new target. The last trade closes the hedge. Reversing the
pair negates the gross payoff at equal size. Fees still apply and each
account sizes the next pair from its own NAV.

Smile curvature and the volatility butterfly
---------------------------------------------

Lesson eight uses the same weekly clock and the same five strikes.
The lower put and upper call target 0.25 absolute delta in the interval
[0.20, 0.30]. Sell both ATM options at the common strike :math:`K_0`.
Let :math:`A` be the average of those two entry IVs. The butterfly quote
and the imposed annual pricing IV are

.. math::

   BF = \tfrac12(\sigma_P + \sigma_C) - A, \qquad
   \sigma(K) = 0.55 + c\left(\frac{K/K_0-1}{0.05}\right)^2.

With :math:`c=0.02`, both outer wings gain two volatility points and the
ATM IV is unchanged. The selected strikes stay at 95% and 105% of the
central strike. The risk reversal remains zero. The initial debit in coin
equals the two wing marks less the two ATM marks. A negative debit is a credit.

Each contract represents one underlying unit. At Friday 08:00 UTC the
index :math:`S_T` gives the signed coin payoff per package

.. math::

   \frac{\max(K_P-S_T,0)+\max(S_T-K_C,0)-|S_T-K_0|}{S_T}.

Subtract the signed debit once and multiply by the opening coin NAV for
the option contribution. The wings cap the loss in index points. Conversion
to coin still depends on the settlement index. The engine hedges the sum
of the signed exposures. At a shared settlement and entry, charge turnover
on the change from the carried hedge to the new target. Close the final
hedge once. Multiply each roll's relative turnover by opening NAV before
adding traded hedge units across weeks.

Build this four-leg package with ``vts.multi_leg``. The ``vts.butterflies``
preset uses three strikes and a single option right.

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
