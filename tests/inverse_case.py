"""Deterministic inverse-account scenarios built on the native OCA simulator."""

import numpy as np
import pandas as pd
import qis
from option_chain_analytics import OptionsDataDFs, generate_simulated_options_data
from vol_trading_strats.backtest.account_report_data import (
    AccountSpecs,
    DeltaHedging,
    DeltaType,
    PnlAccounting,
)
from vol_trading_strats.backtest.strategies_config import GenericOptionStrategy
from vol_trading_strats.backtest.generate_model_portfolio import generate_model_portfolio
from vol_trading_strats.backtest.backtest_account_portfolio import backtest_account_portfolio

H = pd.Timedelta(hours=1)
OPEN = pd.Timestamp("2024-01-05 08:00", tz="UTC")
ROLL = OPEN + 168 * H
END = ROLL + 168 * H
PERIOD = qis.TimePeriod(OPEN - 8 * H, END)
SPEC = AccountSpecs(
    pnl_accounting=PnlAccounting.COIN,
    account_id="Coin",
    initial_deposit_coin=1000.0,
    trade_level_coin=1000.0,
    delta_trc_volume=0.0003,
    traded_premium_charge=0.005,
    delta_hedging=DeltaHedging.DYNAMIC,
    delta_type=DeltaType.NET_MARKED,
)
STRAT = GenericOptionStrategy()


def panel():
    # OCA supplies strikes, symbols, IVs, Greeks and exact times. Override spot,
    # forward, premium and delta inputs to give hand-calculable inverse cash flows.
    times = [OPEN, OPEN + H, OPEN + 8 * H, OPEN + 24 * H, ROLL - H, ROLL, ROLL + H, END - H]
    simulated = generate_simulated_options_data(
        ticker="BTC",
        value_times=times,
        expiries=[ROLL, END],
        spot_prices=[100.0] * len(times),
        contract_size=1.0,
    )
    x = simulated.chain_ts.reset_index(drop=True).copy()
    x["forward_price"] = 103.0
    x["usd_multiplier"] = 100.0
    x["mark_price"] = np.where(x.optiontype == "C", 0.06, 0.04)
    x["bid_price"] = x.mark_price - 0.01
    x["ask_price"] = x.mark_price + 0.03
    x["delta"] = np.where(x.optiontype == "C", 0.65, -0.35)
    x.loc[(x.exchange_time >= OPEN + 8 * H) & (x.optiontype == "C"), "delta"] = 0.60
    # OCA generates strictly positive maturities. Supply the exchange's
    # terminal marks explicitly for both expiring series.
    settlement = x[x.expiry - x.exchange_time == H].copy()
    settlement["exchange_time"] = settlement.expiry
    settlement["ttm"] = 0.0
    settlement["mark_price"] = abs(settlement.strike - 100.0) / 100.0
    x = pd.concat([x, settlement], ignore_index=True).sort_values("exchange_time", kind="stable")
    idx = pd.date_range(OPEN - 8 * H, END, freq="h")
    spot = pd.DataFrame(dict(close=100.0, mark_price=101.0, funding_rate=0.0), index=idx)
    spot.loc[OPEN + H :, "mark_price"] = 102.0
    spot.loc[OPEN + 8 * H : OPEN + 15 * H, "funding_rate"] = np.arange(1, 9) * 1e-4
    spot.loc[OPEN + 16 * H, "funding_rate"] = 0.08  # no quote at this posting
    spot.loc[END, "funding_rate"] = 0.001  # partial last block
    return OptionsDataDFs(chain_ts=x, spot_data=spot, ticker="BTC")


def run_account(data, forward=True):
    model = generate_model_portfolio(data, PERIOD, STRAT, is_apply_open_interest_filter=False)
    return backtest_account_portfolio(
        data,
        model,
        SPEC,
        STRAT,
        PERIOD,
        account_portfolio_event_freq="h",
        hour_offset=None,
        record_account_portfolio_history_log=True,
        use_forward_delta=forward,
    )


def canonical(report):
    h = report.get_account_portfolio_history_log()
    h = h[h.log_type_account.isin(["add_account", "close_account"])]
    h = h[["timestamp", "log_type_account", "contract", "num_contracts", "execution_price_coin"]]
    h = h.sort_values(["timestamp", "log_type_account", "contract"]).reset_index(drop=True)
    p = report.pnl_coin
    ledger = (
        pd.DataFrame(
            dict(
                nav=p.portfolio_nav,
                option_net=p.cum_option_total_pnl.diff().fillna(0),
                hedge=report.portfolio_delta_hedge_coin,
                hedge_gross=p.cum_delta_pnl.diff().fillna(0)
                + p.delta_tr_costs
                - p.delta_funding_costs,
                funding=p.delta_funding_costs,
                hedge_cost=p.delta_tr_costs,
            )
        )
        .rename_axis("timestamp")
        .reset_index()
    )
    return {
        name: frame.to_csv(
            index=False, date_format="%Y-%m-%dT%H:%M:%SZ", float_format="%.12f", lineterminator="\n"
        )
        for name, frame in [("trades", h), ("nav", ledger)]
    }
