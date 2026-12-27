"""Lesson 2. Express a preset in legs, then change its strikes and signed quantities."""

from enum import Enum
import pandas as pd
from option_chain_analytics import OptionsDataDFs, generate_simulated_options_data

import vol_trading_strats as vts


def market():
    """Omit one call on the seed date to demonstrate a rejected package."""
    times = pd.date_range("2024-01-01 23:00", periods=3, freq="D", tz="UTC")
    panel = generate_simulated_options_data(
        ticker="DEMO",
        value_times=times,
        expiries=[times[0] + pd.Timedelta(days=32)],
        spot_prices=[100.0, 100.0, 101.0],
        strike_multipliers=[0.95, 1.0, 1.05],
    )
    q = panel.chain_ts
    omit = q.exchange_time.eq(times[0]) & q.optiontype.eq("C") & q.strike.eq(105)
    return OptionsDataDFs(chain_ts=q.loc[~omit].copy(), spot_data=panel.spot_data, ticker="DEMO")


def strategies(data):
    # Two ATM selectors share the same strike and expiry.
    preset = vts.short_straddles(data)
    linked = vts.multi_leg(data, legs=[vts.Leg("P", -1, atm=True), vts.Leg("C", -1, atm=True)])
    # An independent strike per leg. A negative quantity sells the put.
    custom = vts.multi_leg(data, legs=[vts.Leg("P", -1, strike=95), vts.Leg("C", 2, strike=105)])
    return preset, linked, custom


class Locals(Enum):
    MULTI_LEG = 1


def run_local(local: Locals):
    if local is not Locals.MULTI_LEG:
        raise ValueError(f'Unknown local case: {local}')
    preset, linked, custom = strategies(market())
    if not preset.model_portfolio.equals(linked.model_portfolio):
        raise AssertionError("Preset and explicit ATM decisions differ")
    print("Synthetic OCA options | signed quantities per package")
    print("short_straddles and multi_leg produce identical dated instructions.")
    for label, result in [
        ("Linked ATM straddle", linked),
        ("Independent 95 put and 105 calls", custom),
    ]:
        print(f"\n{label}")
        print(
            result.portfolio_options[
                ["trade_id", "contract", "strike", "ratio", "entry_mark", "exit_mark"]
            ].to_string(index=False, float_format="{:.5f}".format)
        )
        print(
            result.model_portfolio[
                ["timestamp", "log_type_model", "trade_id", "allocated_size"]
            ].to_string(index=False)
        )
    print("\nThe missing 105 call on the first day rejects the whole package.")
    print(custom.rejections.to_string(index=False))


if __name__ == '__main__':
    run_local(local=Locals.MULTI_LEG)
