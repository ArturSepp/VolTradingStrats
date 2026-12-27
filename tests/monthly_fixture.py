"""Five dated instructions for the deterministic index-call test panel."""

from pathlib import Path

import pandas as pd

from vol_trading_strats.backtest.strategies_config import SingleLegStrategy

VIX_MONTHLY_ATM_CALL_SHORT = SingleLegStrategy.ATM_CALL_SHORT.value


def generate_vix_monthly_atm_call_model_log(options_data):
    path = Path(__file__).with_name("fixtures") / "monthly.csv"
    events = pd.read_csv(path, parse_dates=["timestamp", "date"])
    panel = options_data.chain_ts.set_index(["exchange_time", "contract"], drop=False)
    events["contract_data"] = [
        panel.loc[(event.date, event.contract)].to_dict() for event in events.itertuples()
    ]
    return events
