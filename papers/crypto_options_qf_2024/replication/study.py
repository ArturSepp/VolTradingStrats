"""Study orchestration. All portfolio arithmetic lives in vol_trading_strats."""

from dataclasses import replace

import pandas as pd
from option_chain_analytics import OptionsDataDFs

from vol_trading_strats.backtest.funding import Funding
from vol_trading_strats.backtest.inverse import backtest_inverse

from . import validation
from .inputs import market, observations
from .specs import MARKS, OOS, SLOTS, STRADDLE, TENORS, WEEKS, strategies
from .tables import metrics
from .trace import instructions


def account(coin, orders, quotes, prices, books, study, dest, usd=False):
    dest.mkdir(parents=True, exist_ok=True)
    selection = "volume" if "prior_volume" in orders else "interest"
    instructions(orders, quotes, books, selection).to_csv(dest / "model.csv", index=False)
    data = OptionsDataDFs(chain_ts=quotes, spot_data=prices, ticker=coin)
    book = backtest_inverse(
        data, orders, books, study.costs, study.funding, usd=usd, liquidate=study.close
    )
    book.hourly.to_parquet(dest / "ledger.parquet")
    book.rolls.to_csv(dest / "rolls.csv", index=False)
    book.positions.to_csv(dest / "positions.csv", index=False)
    return book


def marks(coin, cache, inputs, dest, completed=False):
    prices = market(coin, inputs)
    prices["funding_proxy"] = prices.source.ne("Deribit interest_1h")
    orders = pd.read_parquet(cache / f"{coin}_decisions.parquet").dropna(subset=SLOTS)
    selected = pd.read_parquet(cache / f"{coin}_quotes.parquet")
    dest = dest / coin
    dest.mkdir(parents=True, exist_ok=True)
    if completed:
        prices = prices.loc[WEEKS.clock]
        orders = orders[
            (orders.tenor == "W")
            & (orders.entry >= prices.index[0])
            & (orders.expiry <= prices.index[-1])
        ]
        x = observations(orders, selected, prices, ["ATM C", "ATM P"])
        return weekly(coin, orders, x, prices, WEEKS, dest)
    validation.prices(prices, MARKS.clock)
    prices.to_parquet(dest / "prices.parquet")
    tables = {}
    for tenor in "WMQ":
        subset = orders[orders.tenor == tenor]
        x = observations(subset, selected, prices, SLOTS)
        validation.options(coin, x, subset, SLOTS, reconstructed=False)
        x.to_parquet(dest / f"{tenor}_observations.parquet", index=False)
        for k, freq in TENORS.items():
            if freq != tenor:
                continue
            book = account(
                coin, subset, x, prices, strategies(k), MARKS, dest / f"T{k}", usd=k == 2
            )
            nav = book.hourly.nav.copy()
            nav.insert(0, coin, prices.index_price / prices.index_price.iloc[0])
            nav.to_parquet(dest / f"T{k}" / "nav.parquet")
            tables[k] = metrics(nav.iloc[::24])
            print(coin, k, len(subset), "rolls")
    result = pd.concat(tables, names=["table", "series"]).assign(coin=coin).reset_index()
    result.to_csv(dest / "tables.csv", index=False)
    return result


def weekly(coin, orders, x, prices, study, dest):
    from .tables import weekly_stats

    validation.prices(prices, study.clock)
    validation.options(coin, x, orders, ["ATM C", "ATM P"], reconstructed=study == OOS)
    rows = []
    dest.mkdir(parents=True, exist_ok=True)
    prices.to_parquet(dest / "prices.parquet")
    x.to_parquet(dest / "observations.parquet", index=False)
    orders.to_csv(dest / "orders.csv", index=False)
    base = "base" if study == OOS else "standard"
    for name, exposure in [(base, Funding.TARGET), ("held", Funding.PRIOR)]:
        book = account(
            coin, orders, x, prices, STRADDLE, replace(study, funding=exposure), dest / name
        )
        row, daily = weekly_stats(book, prices, name, study == OOS)
        daily.to_csv(dest / name / "daily.csv")
        if name == "base":
            data = OptionsDataDFs(chain_ts=x, spot_data=prices, ticker=coin)
            row["breakeven_bp"] = break_even(orders, data, study)
        rows.append(dict(coin=coin, mode=name, **row))
    stats = pd.DataFrame(rows)
    stats.to_csv(dest / "stats.csv", index=False)
    return stats


def break_even(orders, data, study):
    """Re-size from equity at each trial rate. Both inherited hedges and costs change."""
    low, high = 0.0, 15.0
    for _ in range(33):
        midpoint = (low + high) / 2
        fees = replace(study.costs, hedge_rate=midpoint / 10000)
        x = backtest_inverse(
            data, orders, STRADDLE, fees, study.funding, usd=False, liquidate=True
        ).rolls
        if (x.end_nav / x.start_nav - 1).mean() > 0:
            low = midpoint
        else:
            high = midpoint
    return (low + high) / 2
