"""Settlement-clock decisions and an independent weekly inverse replay."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from option_chain_analytics import OptionsDataDFs

import vol_trading_strats as vts
from tests.test_multi_leg import chain
from vol_trading_strats.synthetic import inverse_panel

HOUR = pd.Timedelta(hours=1)
Market = tuple[OptionsDataDFs, pd.DataFrame]
RULES = {"max_entry_dte": 7, "exit_dte": 0}


@pytest.fixture(scope="module")
def market() -> Market:
    return inverse_panel()


@pytest.fixture(scope="module")
def fridays(market: Market) -> SimpleNamespace:
    data, _ = market
    t = data.chain_ts.exchange_time
    return SimpleNamespace(
        chain_ts=data.chain_ts.loc[t.dt.day_of_week.eq(4) & t.dt.hour.eq(8)],
        spot_data=data.spot_data,
    )


@pytest.fixture(scope="module")
def weekly(fridays: SimpleNamespace) -> vts.StrategyResults:
    return vts.short_straddles(fridays, **RULES)


def test_decisions_match_predetermined_pairs(market: Market, weekly: vts.StrategyResults) -> None:
    data, reference = market
    chosen = weekly.opportunities.loc[weekly.opportunities.selected]
    assert len(chosen) == 59, weekly.rejections.reason.value_counts().to_dict()
    assert chosen.status.tolist() == ["settled"] * 58 + ["open"]
    assert chosen.entry_time.tolist() == reference.entry.tolist()[1:]
    assert chosen.expiry.tolist() == reference.expiry.tolist()[1:]
    assert chosen.exit_time.tolist()[:-1] == reference.expiry.tolist()[1:-1]
    assert pd.isna(chosen.exit_time.iloc[-1])
    assert chosen[["exit_value", "mark_pnl", "mark_return"]].isna().all().all()
    assert weekly.summary.closed.sum() == 59  # Includes the unselected seed opportunity.
    assert weekly.summary.open.sum() == 1
    assert weekly.summary[["mean_mark_return", "median_mark_return"]].isna().all().all()
    lots = weekly.portfolio_options
    assert lots.exit_mark.isna().all() and lots.fallback_reason.isna().all()
    for right in ("P", "C"):
        contracts = lots.loc[lots.right == right, "contract"]
        assert contracts.tolist() == reference[f"ATM {right}"].tolist()[1:]

    orders, legs = vts.inverse_orders(data, weekly.model_portfolio)
    assert legs == {"leg1": -1.0, "leg2": -1.0}
    expected = reference.loc[1:, ["entry", "expiry", "ATM P", "ATM C"]].reset_index(drop=True)
    pd.testing.assert_frame_equal(
        orders.rename(columns={"leg1": "ATM P", "leg2": "ATM C"}),
        expected,
    )


def _costs() -> vts.Costs:
    return vts.Costs(
        fill=vts.Price.SIDE,
        fee_base=vts.Price.MID,
        premium_rate=0.005,
        hedge_rate=0.0005,
    )


def test_hourly_replay_matches_independent_book(
    market: Market, weekly: vts.StrategyResults
) -> None:
    data, reference = market
    orders, legs = vts.inverse_orders(data, weekly.model_portfolio)
    costs = _costs()
    actual = vts.backtest_inverse(
        data,
        orders,
        books={"Short Straddle": legs},
        costs=costs,
        funding=vts.Funding.TARGET,
        usd=False,
        liquidate=True,
    )
    expected = vts.backtest_inverse(
        data,
        reference.iloc[1:].reset_index(drop=True),
        books={"Short Straddle": {"ATM P": -1.0, "ATM C": -1.0}},
        costs=costs,
        funding=vts.Funding.TARGET,
        usd=False,
        liquidate=True,
    )
    actual.check()
    expected.check()
    for result, target in ((actual.hourly, expected.hourly), (actual.rolls, expected.rolls)):
        pd.testing.assert_frame_equal(
            result,
            target,
            check_exact=False,
            atol=1e-12,
            rtol=0,
        )
    assert f"{actual.hourly.nav.iloc[-1, 0]:.9f}" == "4.432631214"


def test_unfinished_roll_stays_open(market: Market, weekly: vts.StrategyResults) -> None:
    data, reference = market
    end = reference.entry.iloc[2] + 12 * HOUR
    partial = OptionsDataDFs(
        chain_ts=data.chain_ts.loc[data.chain_ts.exchange_time <= end],
        spot_data=data.spot_data.loc[:end],
        ticker="SIM",
    )
    log = weekly.model_portfolio
    orders, legs = vts.inverse_orders(partial, log.loc[log.timestamp <= end])
    assert len(orders) == 2 and orders.expiry.iloc[-1] > end
    costs = _costs()
    args = (partial, orders, {"Short Straddle": legs}, costs, vts.Funding.TARGET)
    with pytest.raises(ValueError, match="partial terminal roll"):
        vts.backtest_inverse(
            *args,
            usd=False,
            liquidate=True,
        )
    ledger = vts.backtest_inverse(
        *args,
        usd=False,
        liquidate=False,
    )
    ledger.check()
    assert ledger.hourly.index[-1] == end


def _friday_only(t: pd.Timestamp, choices: pd.DataFrame) -> tuple[str, float] | None:
    if t.day_of_week == 4 and t.hour == 8:
        return choices.package_id.iloc[0], 1.0
    return None


def test_exact_expiry_and_next_observed_close(market: Market, weekly: vts.StrategyResults) -> None:
    data, reference = market
    expiry = reference.expiry.iloc[1]
    sample = data.chain_ts.loc[data.chain_ts.exchange_time < reference.expiry.iloc[2]]
    result = vts.short_straddles(
        SimpleNamespace(chain_ts=sample),
        policy=_friday_only,
        **RULES,
    )
    log = result.model_portfolio
    assert not log.timestamp.isin([expiry.normalize(), expiry - HOUR]).any()
    assert log.loc[log.timestamp == expiry, "log_type_model"].tolist() == [
        "close", "close", "add", "add"
    ]
    pd.testing.assert_frame_equal(log, weekly.model_portfolio.iloc[:6])
    pd.testing.assert_frame_equal(log.iloc[:2, 2:], log.iloc[2:4, 2:].reset_index(drop=True))

    gap = SimpleNamespace(chain_ts=sample.loc[sample.exchange_time != expiry])
    delayed = vts.short_straddles(
        gap,
        policy=_friday_only,
        **RULES,
    ).model_portfolio
    times = delayed.loc[delayed.log_type_model == "close", "timestamp"]
    assert times.tolist() == [expiry + HOUR] * 2
    with pytest.raises(vts.ModelPortfolioError, match="coincide with expiry") as error:
        vts.inverse_orders(gap, delayed)
    assert error.value.rejections.timestamp.tolist() == [expiry + HOUR] * 2


def test_friday_prefixes_and_explicit_legs(
    fridays: SimpleNamespace, weekly: vts.StrategyResults
) -> None:
    explicit = vts.multi_leg(
        fridays,
        legs=[vts.Leg("P", -1, atm=True), vts.Leg("C", -1, atm=True)],
        **RULES,
    )
    full = weekly.model_portfolio
    pd.testing.assert_frame_equal(explicit.model_portfolio, full)
    pd.testing.assert_frame_equal(explicit.opportunities, weekly.opportunities)
    times = fridays.chain_ts.exchange_time
    for cutoff in times.drop_duplicates().sort_values():
        prefix = SimpleNamespace(
            chain_ts=fridays.chain_ts.loc[times <= cutoff],
            spot_data=fridays.spot_data.loc[:cutoff],
        )
        events = vts.short_straddles(prefix, **RULES).model_portfolio
        expected = full.loc[full.timestamp <= cutoff]
        pd.testing.assert_frame_equal(events, expected, check_dtype=not expected.empty)


@pytest.mark.parametrize(
    "field, value",
    [
        ("exit_dte", False),
        ("exit_dte", 0.0),
        ("exit_dte", -1),
        ("exit_dte", 7),
        ("max_entry_dte", True),
        ("max_entry_dte", 0),
        ("dte_interval", False),
        ("dte_interval", -1),
    ],
)
def test_dte_domain(fridays: SimpleNamespace, field: str, value: float) -> None:
    with pytest.raises(ValueError, match=field):
        vts.short_straddles(fridays, **{**RULES, field: value})


def test_atm_reference_priority_and_missing_observations() -> None:
    quotes = chain(expiries=(8,), days=(0, 1))
    quotes["underlying_price"] = 95.0
    quotes["index_price"] = 100.0
    quotes["spot_price"] = 105.0
    entry = quotes.exchange_time.max()
    current = quotes.exchange_time == entry
    # Positive finite observations have median 90 even with an outlier.
    quotes.loc[current, "forward_price"] = [85, 90, 150, 0, -1, np.inf, *([np.nan] * 4)]
    spot = pd.DataFrame({"close": [110.0]}, index=[entry])
    panel = SimpleNamespace(chain_ts=quotes, spot_data=spot)
    for field, strike, reason in [
        ("forward_price", 90, None),
        ("underlying_price", 95, None),
        ("index_price", 100, "index_price"),
        ("spot_price", 105, "spot_price"),
        ("close", 110, "spot_close"),
    ]:
        legs = vts.short_straddles(panel, **RULES).portfolio_options
        assert legs.strike.tolist() == [strike, strike]
        if reason is None:
            assert legs.fallback_reason.isna().all()
        else:
            assert legs.fallback_reason.tolist() == [reason, reason]
        if field != "close":
            quotes.loc[current, field] = [np.inf, -1, 0, *([np.nan] * 7)]
    spot.index = [entry + HOUR]
    missing = vts.short_straddles(panel, **RULES)
    assert missing.model_portfolio.empty
    assert missing.rejections.reason.tolist() == ["missing_atm_reference"]


@pytest.mark.parametrize("field", ["source_time", "source_timestamp", "quote_time"])
def test_provenance_before_selection_and_at_entry(
    fridays: SimpleNamespace, weekly: vts.StrategyResults, field: str
) -> None:
    quotes = fridays.chain_ts.copy()
    quotes[field] = quotes.exchange_time + HOUR
    panel = SimpleNamespace(chain_ts=quotes)
    with pytest.raises(ValueError, match=f"Future {field}"):
        vts.short_straddles(panel, **RULES)
    with pytest.raises(vts.ModelPortfolioError, match=f"Future {field}"):
        vts.inverse_orders(panel, weekly.model_portfolio)
    quotes[field] = quotes.exchange_time.dt.tz_localize(None)
    with pytest.raises(ValueError, match="timezone-aware"):
        vts.short_straddles(panel, **RULES)


def test_weighted_legs_holds_and_five_column_log(
    fridays: SimpleNamespace, weekly: vts.StrategyResults
) -> None:
    log = weekly.model_portfolio.iloc[:6].copy()
    log.loc[log.leg_id == "leg1", "allocated_size"] = 2.5
    log["leg_id"] = log.leg_id.map({"leg1": "put", "leg2": "call"})
    # The next roll lists its legs in the opposite order.
    named, weights = vts.inverse_orders(fridays, log.iloc[[0, 1, 2, 3, 5, 4]])
    assert list(named) == ["entry", "expiry", "put", "call"]
    assert weights == {"put": 2.5, "call": -1.0}
    assert named.put.tolist() == log.contract.iloc[[0, 4]].tolist()
    flat = log.loc[:, list(vts.MODEL_PORTFOLIO_COLUMNS)]
    hold = flat.iloc[[0]].assign(
        log_type_model="hold",
        allocated_size=0.0,
    )
    orders, legs = vts.inverse_orders(fridays, pd.concat([hold, flat]))
    assert legs == {"leg1": 2.5, "leg2": -1.0}
    pd.testing.assert_frame_equal(orders, named.rename(columns={"put": "leg1", "call": "leg2"}))
    complete, _ = vts.inverse_orders(fridays, weekly.model_portfolio.iloc[:8])
    assert complete.entry.tolist() == orders.entry.tolist()


@pytest.mark.parametrize(
    "problem, reason",
    [
        ("missing", "Missing entry quote"),
        ("duplicate", "Duplicate entry quote"),
        ("mixed", "common later expiry"),
        ("expired", "common later expiry"),
    ],
)
def test_exact_entry_metadata(
    market: Market, weekly: vts.StrategyResults, problem: str, reason: str
) -> None:
    data, _ = market
    log = weekly.model_portfolio.iloc[:2]
    first = log.iloc[0]
    quotes = data.chain_ts.copy()
    match = (quotes.exchange_time == first.timestamp) & (quotes.contract == first.contract)
    if problem == "missing":
        # The exact same option is quoted one hour later.
        later = quotes.exchange_time == first.timestamp + HOUR
        assert (later & quotes.contract.eq(first.contract)).any()
        quotes = quotes.loc[~match]
    elif problem == "duplicate":
        quotes = pd.concat([quotes, quotes.loc[match]])
    elif problem == "mixed":
        quotes.loc[match, "expiry"] += HOUR
    else:
        quotes.loc[quotes.exchange_time == first.timestamp, "expiry"] = first.timestamp
    with pytest.raises(vts.ModelPortfolioError, match=reason) as error:
        vts.inverse_orders(SimpleNamespace(chain_ts=quotes), log)
    bad = error.value.rejections
    assert first.trade_id in bad.trade_id.values
    assert bad.rejection_reason.str.contains(reason).all()


@pytest.mark.parametrize(
    "row, field, value, reason",
    [
        (2, "contract", "OTHER", "contract or leg identity"),
        (2, "trade_id", "NEW", "Unmatched close"),
        (2, "leg_id", "OTHER", "contract or leg identity"),
        (2, "allocated_size", 1.0, "whole lot"),
        (4, "allocated_size", -2.0, "Changed legs or weights"),
        (4, "allocated_size", 0.0, "finite and nonzero"),
        (4, "allocated_size", np.inf, "finite and nonzero"),
        (4, "leg_id", "leg2", "Duplicate leg_id"),
        (4, "leg_id", "expiry", "reserved leg"),
        (4, "leg_id", "entry", "reserved leg"),
        (4, "package_id", "OTHER", "Multiple package_id"),
        (4, "trade_id", "1_leg1", "Duplicate trade_id"),
        (4, "log_type_model", "unknown", "Unsupported action"),
    ],
)
def test_invalid_lot_or_package(
    fridays: SimpleNamespace,
    weekly: vts.StrategyResults,
    row: int,
    field: str,
    value: str | float,
    reason: str,
) -> None:
    log = weekly.model_portfolio.iloc[:6].copy()
    log.loc[row, field] = value
    with pytest.raises(vts.ModelPortfolioError, match=reason) as error:
        vts.inverse_orders(fridays, log)
    bad = error.value.rejections
    assert bad.status.eq("rejected").all()
    assert bad.rejection_reason.str.contains(reason).all()
    assert (bad.trade_id.eq(log.loc[row, "trade_id"]) & bad[field].eq(value)).any()


def test_incomplete_batches_and_early_close(
    fridays: SimpleNamespace, weekly: vts.StrategyResults
) -> None:
    log = weekly.model_portfolio.iloc[:8].copy()
    for partial, missing in [
        (log.drop(index=[2, 3]), [0, 1]),
        (log.drop(index=2), [0]),
        (log.drop(index=7), [5]),
    ]:
        with pytest.raises(vts.ModelPortfolioError, match="Missing whole-lot close") as error:
            vts.inverse_orders(fridays, partial)
        assert error.value.rejections.trade_id.tolist() == log.trade_id.iloc[missing].tolist()
    with pytest.raises(vts.ModelPortfolioError, match="Changed legs or weights") as error:
        vts.inverse_orders(fridays, log.drop(index=[5, 7]))
    assert error.value.rejections.trade_id.tolist() == [log.trade_id.iloc[4]]
    log.loc[[2, 3], "timestamp"] -= HOUR
    with pytest.raises(vts.ModelPortfolioError, match="coincide with expiry") as error:
        vts.inverse_orders(fridays, log)
    assert error.value.rejections.timestamp.tolist() == log.timestamp.iloc[2:4].tolist()


def test_empty_and_malformed_logs(
    fridays: SimpleNamespace, weekly: vts.StrategyResults
) -> None:
    log = weekly.model_portfolio.iloc[:2]
    for malformed in (
        None,
        log.iloc[:0],
        log.assign(log_type_model="hold"),
        log.drop(columns="contract"),
        log.drop(columns="package_id"),
        log.assign(timestamp=log.timestamp.dt.tz_localize(None)),
    ):
        with pytest.raises(vts.ModelPortfolioError) as error:
            vts.inverse_orders(fridays, malformed)
        assert "rejection_reason" in error.value.rejections
