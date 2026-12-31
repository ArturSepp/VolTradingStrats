Troubleshooting
===============

*Author:* `Artur Sepp <https://github.com/ArturSepp>`__ / *First recorded:* `2026-12-27 <https://github.com/ArturSepp/VolTradingStrats/commit/08e8b7243ca2f7f9d21df57c1613166ef42cf361>`__

Implemented in `VolTradingStrats <https://github.com/ArturSepp/VolTradingStrats>`__.
Software citation: `CITATION.cff <https://github.com/ArturSepp/VolTradingStrats/blob/main/CITATION.cff>`__.

**No positions selected.** Check session order, the initial seed observation, expiry range, signed delta, strike availability and the floor on both bid and ask. Inspect ``rejections`` before changing an input.

**A close fails.** Match the event clock, ticker, original trade ID and full signed allocation. A carried mark does not provide a tradable close. For index options select an observed pre-expiry close.

**A ledger fails reconciliation.** Compare each opening balance and signed cash flow. Use float64 inputs before multiplying fees by quantity. Verify account currency and the premium multiplier.

**Examples cannot be imported.** Run from the source root with the chosen environment. Confirm ``python -c "import vol_trading_strats as vts; print(vts.__file__)"`` resolves there or to the intended installed wheel. No historical data configuration is required.
