"""Revalue the historical BTC short straddle on the sparse archive clock."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import qis
from option_chain_analytics import OptionsDataDFs

from vol_trading_strats.backtest.account_report_data import (
    AccountSpecs,
    DeltaHedging,
    DeltaType,
    PnlAccounting,
    PortfolioSizing,
)
from vol_trading_strats.backtest.backtest_account_portfolio import backtest_account_portfolio
from vol_trading_strats.backtest.funding import Funding
from vol_trading_strats.backtest.generate_model_portfolio import generate_model_portfolio
from vol_trading_strats.backtest.settlement import OptionSettlementPolicy
from vol_trading_strats.backtest.strategies_config import BenchmarkOptionStrategy

from .tables import metrics


@dataclass(frozen=True)
class Legacy:
    bp: int
    threshold: float
    funding: Funding

    @property
    def name(self):
        return f"btc_{self.bp}bp_{self.funding.name.lower()}"


CASES = (Legacy(3, 0.02, Funding.LEGACY), Legacy(5, 0, Funding.LEGACY), Legacy(5, 0, Funding.PRIOR))
CLOCK = pd.date_range("2019-04-02", "2024-01-15", freq="h", tz="UTC")


def sensitivity(case: Legacy, cache: Path, market: Path, inputs: Path, dest: Path):
    """Truncate the last 8h block at midnight before asking OCA to group it."""
    period = qis.TimePeriod(CLOCK[0], CLOCK[-1])
    perp = (
        pd.read_feather(market / "BTC_perp_freq_H.feather").set_index("timestamp").loc[: CLOCK[-1]]
    )
    strategy = BenchmarkOptionStrategy.ATM_STRADDLE_SHORT.value
    spec = AccountSpecs(
        pnl_accounting=PnlAccounting.COIN,
        account_id="Coin",
        initial_deposit_coin=1000.0,
        trade_level_coin=1000.0,
        portfolio_sizing=PortfolioSizing.COIN_NAV_LEVEL,
        delta_risk_var_limit=case.threshold or None,
        delta_trc_volume=case.bp / 10000,
        traded_premium_charge=0.005,
        is_trade_at_bid_ask=False,
        delta_hedging=DeltaHedging.DYNAMIC,
        delta_type=DeltaType.NET_MARKED,
    )

    def provider(kind):
        return OptionsDataDFs(
            chain_ts=pd.read_feather(cache / f"BTC_{kind}.feather"), spot_data=perp, ticker="BTC"
        )

    model = generate_model_portfolio(
        provider("rolls"),
        period,
        strategy,
        portfolio_event_freq="D",
        hour_offset=8,
        legacy_selection=True,
    )
    rates = None
    if case.funding == Funding.PRIOR:
        rates = pd.read_csv(
            inputs / "BTC_inputs.csv.gz", index_col=0, parse_dates=True
        ).fund.reindex(CLOCK)
    elif case.funding != Funding.LEGACY:
        raise ValueError("Historical account uses prior exposure")
    entries = []
    data = provider("marks")
    account = backtest_account_portfolio(
        data,
        model,
        spec,
        strategy,
        period,
        account_portfolio_event_freq="h",
        hour_offset=None,
        settlement_policy=OptionSettlementPolicy.CRYPTO_EXPIRY_MARK,
        use_forward_delta=True,
        exact_hourly_end=True,
        realized_funding=rates,
        entry_log=entries,
    )
    p = account.pnl_coin
    fills = pd.concat(entries, ignore_index=True)
    fills["source_time"] = fills.contract_data.map(lambda row: row["exchange_time"])
    fee = -(fills.slippage_coin.abs() * fills.num_contracts.abs()).groupby(fills.timestamp).sum()
    flows = pd.DataFrame(
        {
            "option": p.cum_option_total_pnl.diff().fillna(0),
            "funding": p.delta_funding_costs,
            "hedge_fee": -p.delta_tr_costs,
            "perp": p.cum_delta_pnl.diff().fillna(0) - p.delta_funding_costs + p.delta_tr_costs,
        }
    )
    flows["option_fee"] = fee.reindex(flows.index, fill_value=0)
    flows["option"] -= flows.option_fee
    nav = p.portfolio_nav
    opening = nav.shift(fill_value=1000.0)
    error = nav - opening - flows.sum(axis=1)
    if not np.isfinite(error).all() or error.abs().max() >= 1e-9:
        raise ArithmeticError(f"Unbalanced archive at {error.abs().idxmax()}")
    observed = nav.index.isin(data.chain_ts.exchange_time)
    ledger = flows.assign(
        opening=opening,
        nav=nav,
        hedge=account.portfolio_delta_hedge_coin,
        observed=observed,
        residual=error,
    )
    dest.mkdir(parents=True, exist_ok=True)
    ledger.to_parquet(dest / f"{case.name}.parquet")
    fills.drop(columns="contract_data").to_csv(dest / f"{case.name}_fills.csv", index=False)
    # Use the same qis calendar as the full paper tables.
    bench = data.get_spot_and_perp_price(index=nav.index)[0]
    stats = metrics(pd.DataFrame({"BTC": bench, "book": nav}).iloc[::24]).loc["book"]
    stats.to_csv(dest / f"{case.name}.csv")
    return ledger, fills, stats
