"""Independent hand calculations and failure cases for public account replay."""

import logging

import numpy as np
import pandas as pd
import pytest
import qis
from option_chain_analytics import OptionsDataDFs

import vol_trading_strats as ss
from tests.backtest.equity_settlement_test import _equity_eod_options_data
from tests.inverse_case import (
    END,
    OPEN,
    PERIOD,
    ROLL,
    SPEC,
    STRAT,
    H,
    canonical,
    panel,
    run_account,
)
from tests.test_model_portfolio import hand_events
from tests.test_public_api import make_oca_data
from vol_trading_strats.backtest.backtest_account_portfolio import (
    backtest_account_portfolio as legacy,
)
from vol_trading_strats.backtest.backtest_account_portfolio import evaluate_portfolio_pnl
from vol_trading_strats.backtest.generate_model_portfolio import generate_model_portfolio
from vol_trading_strats.backtest.settlement import prepare_options_data_for_backtest
from vol_trading_strats.backtest.strategies_config import BenchmarkOptionStrategy as Bench

USD = ss.AccountSpecs(
    initial_deposit_usd=100_000,
    trade_level_usd=10_000,
    portfolio_sizing=ss.PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
)
INDEX = ss.OptionSettlementPolicy.US_INDEX_OPTION_MARK
EQUITY = ss.OptionSettlementPolicy.US_EQUITY_CASH


@pytest.fixture(scope="module")
def data():
    return panel()


def crypto(data, spec=SPEC, events=None, **kwargs):
    return ss.backtest_account_portfolio(
        data,
        model_portfolio=hand_events() if events is None else events,
        account_specs=spec,
        settlement_policy=ss.OptionSettlementPolicy.CRYPTO_EXPIRY_MARK,
        account_portfolio_event_freq="h",
        time_period=PERIOD,
        use_forward_delta=True,
        **kwargs,
    )


def eod(data, events, spec=USD, policy=INDEX, **kwargs):
    return ss.backtest_account_portfolio(
        data,
        model_portfolio=events,
        account_specs=spec,
        settlement_policy=policy,
        account_portfolio_event_freq="B",
        hour_offset=23,
        **kwargs,
    )


@pytest.mark.parametrize("split", [False, True])
def test_signed_value_and_pnl_are_distinct(split):
    marks = pd.DataFrame({"mark_price": [0.04, 0.06], "usd_multiplier": 100.0}, index=["P", "C"])
    lots = pd.DataFrame(
        {
            "contract": ["P", "C", "P"] if split else ["P", "C"],
            "num_contracts": [-1, 2, -2] if split else [-3, 2],
            "execution_price_coin": [0.03, 0.05, 0.03] if split else [0.03, 0.05],
        }
    )
    lots["execution_price_usd"] = lots.execution_price_coin * 100
    assert evaluate_portfolio_pnl(marks, lots, OPEN) == pytest.approx((0, 0, -0.01, -1))


def test_signed_zero_portfolio_reconciles_cash_and_nav(data):
    events = hand_events().iloc[:4].assign(allocated_size=[-3.0, 2.0, -3.0, 2.0])
    spec = SPEC._replace(
        trade_level_coin=1, delta_hedging=ss.DeltaHedging.NONE, traded_premium_charge=0
    )
    r = crypto(data, spec, events)
    x = r.account_ledger.loc[OPEN]
    assert x.gross_option_units == 5
    assert x.net_option_units == -1
    assert x.option_value == pytest.approx(0)
    assert x.cash == x.nav == 1000
    assert r.pnl_coin.portfolio_nav.loc[OPEN] == 1000


def test_exact_legacy_history_and_immediate_entry_costs(data):
    old = run_account(data)
    reference = crypto(data, historical=True, record_account_portfolio_history_log=True)
    assert canonical(reference) == canonical(old)
    pd.testing.assert_frame_equal(reference.pnl_coin, old.pnl_coin, check_exact=True)
    current = crypto(data)
    assert isinstance(current, ss.ReportData)
    assert current.strategy_id == "Portfolio"
    x = current.account_ledger
    assert len(x) == 345
    for t in (OPEN, ROLL):
        assert x.loc[t, "option_fee"] == pytest.approx(0.5)
        assert reference.account_ledger.loc[t, "deferred_entry"] == pytest.approx(0.5)
    diff = x.nav - reference.account_ledger.nav
    np.testing.assert_allclose(diff, np.where(diff.index.isin([OPEN, ROLL]), -0.5, 0), atol=1e-10)
    assert x.nav.loc[END] == pytest.approx(1200.6348825470782, abs=1e-10)


def test_bid_side_entry_then_mark_close(data):
    spec = SPEC._replace(is_trade_at_bid_ask=True, delta_hedging=ss.DeltaHedging.NONE)
    report = crypto(data, spec)
    x = report.account_ledger
    assert x.loc[
        OPEN, ["execution_pnl", "option_fee", "option_value", "cash", "nav"]
    ].tolist() == pytest.approx([-20, 0.4, -100, 1079.6, 979.6])
    closes = report.model_event_log.query("log_type_model == 'close'")
    assert (closes[["mark", "fill_price", "option_fee", "execution_pnl"]] == 0).all().all()
    assert x.loc[END, "nav"] == pytest.approx(1159.2)


def test_hourly_funding_through_gaps_and_before_nav_sizing(data):
    gap = OPEN + 16 * H
    rates = pd.Series(0.0, index=data.spot_data.index)
    rates.loc[[gap, ROLL]] = [0.001, 0.002]
    spec = SPEC._replace(portfolio_sizing=ss.PortfolioSizing.COIN_NAV_LEVEL, trade_level_coin=None)
    now = crypto(data, spec, realized_funding=rates)
    then = crypto(data, spec, realized_funding=rates, historical=True)
    x = now.account_ledger
    assert not x.loc[gap, "option_session"]
    for t in (gap, ROLL):
        expected = -rates.loc[t] * x.loc[t - H, "hedge_units"]
        assert expected != 0
        assert x.loc[t, "funding"] == pytest.approx(expected)

    def size(r):
        return -r.model_event_log.loc[r.model_event_log.trade_id.eq("p2"), "num_contracts"].iat[0]

    assert size(now) - size(then) == pytest.approx(x.loc[ROLL, "funding"])
    assert x.loc[ROLL, "hedge_fee"] == pytest.approx(abs(x.hedge_units.diff().loc[ROLL]) * 0.0003)
    with pytest.raises(ValueError, match="hourly"):
        crypto(data, realized_funding=rates.drop(gap))


def test_reinvested_profit_transfers_to_invested_coins(data):
    spec = SPEC._replace(
        portfolio_sizing=ss.PortfolioSizing.REINVESTED_COIN_LEVEL, trade_level_coin=None
    )
    x = crypto(data, spec).account_ledger
    assert x.loc[ROLL, "invested"] == pytest.approx(1099.5)
    assert x.loc[ROLL, "gross_option_units"] == pytest.approx(2199.0)
    assert x.loc[END, "invested"] == pytest.approx(1099.5 * 1.0995)


@pytest.fixture(scope="module", params=[False, True], ids=["current", "historical"])
def reinvested_report(request):
    d = panel()
    # Vary the USD conversion independently of the synthetic option and hedge quotes.
    d.spot_data.loc[ROLL:, "close"] = 110.0
    d.spot_data.loc[ROLL + 24 * H:, "close"] = 125.0
    spec = SPEC._replace(
        portfolio_sizing=ss.PortfolioSizing.REINVESTED_COIN_LEVEL, trade_level_coin=None
    )
    return crypto(d, spec, historical=request.param)


def test_reinvested_option_attribution_matches_ledger_flows(reinvested_report):
    r = reinvested_report
    x = r.account_ledger
    options = (x.gross_option_pnl + x.execution_pnl - x.option_fee).cumsum() + x.deferred_entry
    hedge = (x.gross_hedge_pnl + x.funding - x.hedge_fee).cumsum()
    assert options.loc[END] == pytest.approx(208.90025)
    p = r.get_coin_base_pnl(with_attribution=True, freq=None)
    assert list(p) == ["Total", "Options", "Delta Hedge"]
    np.testing.assert_allclose(p["Options"], options, atol=1e-10)
    np.testing.assert_allclose(p["Delta Hedge"], hedge, atol=1e-10)
    np.testing.assert_allclose(p["Total"], options + hedge, atol=1e-10)
    coin = r.get_navs_coin(with_attribution=True, freq=None)
    np.testing.assert_allclose(coin["Total"], x.nav)
    np.testing.assert_allclose(coin["Options"], 1000 + options)
    raw = r.get_coin_base_pnl(with_attribution=True, aggregate_options_pnl=False, freq=None)
    np.testing.assert_allclose(raw.cum_option_total_pnl, options, atol=1e-10)
    split = r.get_coin_base_pnl(
        with_attribution=True, aggregate_options_pnl=False, add_option_mtm_pnl=True, freq=None
    )
    np.testing.assert_allclose(split.cum_option_realised_pnl, x.realized.cumsum(), atol=1e-10)
    np.testing.assert_allclose(split.cum_option_realised_pnl + split.option_mtm_pnl, options, atol=1e-10)
    r.check_accounting()


def test_reinvested_usd_base_pnl_separates_original_coin_move(reinvested_report):
    r = reinvested_report
    p = r.get_usd_base_pnl(with_attribution=True, freq=None)
    # The original deposit earns spot P&L separately from the transferred option profits.
    assert p.loc[END, "Options"] == pytest.approx(208.90025 * 125)
    spot_pnl = 1000 * (r.spot_price - 100)
    np.testing.assert_allclose(p["Total"], p["Options"] + p["Delta Hedge"] + spot_pnl, atol=1e-8)
    np.testing.assert_allclose(p["Total"], r.get_usd_base_pnl(freq=None))


def test_reinvested_usd_nav_and_risk_views(reinvested_report):
    r = reinvested_report
    expected = r.account_ledger.nav * r.spot_price
    np.testing.assert_allclose(r.get_navs_usd(freq=None), expected)
    np.testing.assert_allclose(r.get_nav_with_risk()["NAV USD"], expected)
    vol = r.get_usd_nav_vol(freq=None)
    assert vol.index.equals(expected.index) and np.isfinite(vol.iloc[-1])


@pytest.mark.parametrize("freq", [None, "D"])
def test_reinvested_usd_attribution_rebases_at_first_retained_spot(reinvested_report, freq):
    r = reinvested_report
    x = r.account_ledger
    period = qis.TimePeriod(ROLL, END)
    nav = r.get_navs_usd(with_attribution=True, time_period=period, freq=freq)
    assert list(nav) == ["Total", "Options", "Delta Hedge"]
    spot = r.spot_price.loc[nav.index]
    assert (spot.iloc[0], spot.iloc[-1]) == (110, 125)
    balances = x.nav.loc[nav.index]
    expected = (1000 + balances - balances.iloc[0]) * spot
    np.testing.assert_allclose(nav.Total, expected, atol=1e-8)
    np.testing.assert_allclose(nav.Total, r.get_navs_usd(time_period=period, freq=freq))
    hedge = (x.gross_hedge_pnl + x.funding - x.hedge_fee).cumsum().loc[nav.index]
    hedge_change = hedge - hedge.iloc[0]
    np.testing.assert_allclose(nav["Delta Hedge"], 110000 + hedge_change * spot)
    np.testing.assert_allclose(nav.Options, 110000 + (balances - balances.iloc[0] - hedge_change) * spot)
    full = r.get_navs_usd(with_attribution=True, add_spot=True, freq=None)
    np.testing.assert_allclose(full.Total, x.nav * r.spot_price)
    assert full.loc[END, "Options"] == pytest.approx(100000 + 208.90025 * 125)


def test_reinvested_forced_loss_is_attributed_to_options():
    spec = UNHEDGED._replace(
        portfolio_sizing=ss.PortfolioSizing.REINVESTED_COIN_LEVEL, trade_level_coin=None
    )
    r = crypto(shock(shift=0.025), spec, risk_policy=STOP)
    p = r.get_coin_base_pnl(with_attribution=True, freq=None)
    assert p.loc[OPEN + H:, "Options"].eq(-50).all()
    np.testing.assert_allclose(p.Total, p.Options)
    assert r.get_navs_usd(with_attribution=True, freq=None).loc[END, "Total"] == pytest.approx(95000)


def test_replay_same_allocations_under_multiple_accounts():
    data = make_oca_data()
    model = ss.long_calls(data).model_portfolio
    original = model.copy(deep=True)
    a = eod(data, model, strategy_id="A", description="One contract")
    b = eod(data, model, USD._replace(trade_level_usd=20000))
    c = eod(
        data,
        model,
        USD._replace(portfolio_sizing=ss.PortfolioSizing.USD_NAV_LEVEL, trade_level_usd=None),
    )
    pd.testing.assert_frame_equal(model, original)
    assert (a.strategy_id, a.description) == ("A", "One contract")
    for scale, r in [(1, a), (2, b), (10, c)]:
        log = r.model_event_log
        assert log.allocated_size.tolist() == [1, 1]
        assert log.num_contracts.tolist() == [scale, scale]
        assert log.position_units.tolist() == [100 * scale] * 2
        assert log.exposure_usd.tolist() == [10000 * scale] * 2
        x = r.account_ledger
        np.testing.assert_allclose(x.nav, x.cash + x.option_value)
        np.testing.assert_allclose(
            x.nav - 100000, scale * (a.account_ledger.nav - 100000), atol=1e-9
        )
        assert x.option_value.iloc[-1] == 0
        assert x.nav.iloc[-1] != 100000


def test_cash_only_and_open_lots():
    data = make_oca_data()
    log = ss.long_calls(data).model_portfolio
    flat = eod(data, log.iloc[:0])
    assert flat.account_ledger.nav.eq(USD.initial_deposit_usd).all()
    opened = eod(data, log.iloc[:1], USD._replace(is_trade_at_bid_ask=True))
    assert opened.account_ledger.option_value.iloc[-1] > 0
    assert opened.account_ledger.execution_pnl.sum() < 0
    assert opened.account_ledger.realized.sum() == 0


def test_usd_inverse_hedge_funding_and_forward_conversion(data):
    rates = pd.Series(0.001, index=data.spot_data.index)
    spec = USD._replace(
        delta_hedging=ss.DeltaHedging.DYNAMIC,
        delta_type=ss.DeltaType.NET_MARKED,
        delta_trc_volume=0.0003,
    )
    x = crypto(data, spec, realized_funding=rates).account_ledger
    expected = (0.65 - 0.06 - 0.35 - 0.04) * 100 * 103 / 101
    assert x.loc[OPEN, "hedge_units"] == pytest.approx(expected)
    assert x.loc[OPEN + H, "funding"] == pytest.approx(-expected * 100 * 0.001)
    assert x.loc[OPEN + H, "gross_hedge_pnl"] == pytest.approx(expected * 100 / 102)
    assert x.loc[OPEN, "hedge_fee"] == pytest.approx(expected * 101 * 0.0003)


def test_pre_expiry_close_requires_current_mark_even_with_carry():
    data = make_oca_data()
    model = ss.long_calls(data).model_portfolio
    close = model.iloc[-1]
    chain = data.chain_ts
    mask = chain.contract.eq(close.contract) & chain.exchange_time.eq(close.timestamp)
    assert mask.sum() == 1
    missing = OptionsDataDFs(
        chain_ts=chain.loc[~mask].copy(), spot_data=data.spot_data, ticker="DEMO"
    )
    with pytest.raises(ss.ModelPortfolioError, match="Missing"):
        eod(missing, model, max_stale_option_sessions=4)
    with pytest.raises(ss.ModelPortfolioError, match="expiry"):
        eod(data, model, policy=EQUITY)
    with pytest.raises(ValueError, match="DeltaHedging.NONE"):
        eod(data, model, USD._replace(delta_hedging=ss.DeltaHedging.DYNAMIC))


def test_equity_share_cash_and_intrinsic_expiry():
    data = prepare_options_data_for_backtest(_equity_eod_options_data(), settlement_policy=EQUITY)
    model = generate_model_portfolio(
        data,
        data.get_start_end_date(),
        Bench.ATM_STRADDLE_SHORT,
        is_apply_open_interest_filter=False,
        portfolio_event_freq="B",
        hour_offset=23,
    )
    spec = USD._replace(
        delta_hedging=ss.DeltaHedging.DYNAMIC,
        delta_trc_volume=0.001,
        is_trade_at_bid_ask=True,
        traded_premium_charge=0.005,
    )
    r = eod(data, model, spec, EQUITY)
    x = r.account_ledger
    assert x.hedge_fee.sum() > 0
    np.testing.assert_allclose(x.hedge_cash, -x.hedge_units.diff().fillna(0) * r.spot_price)
    np.testing.assert_allclose(x.nav, x.cash + x.hedge_units * r.spot_price + x.option_value)
    # The last session settles the expiring pair and opens next week's pair.
    closes = r.model_event_log.query("log_type_model == 'close'")
    assert len(closes) >= 2
    for lot in closes.itertuples():
        ref = data.chain_ts.loc[data.chain_ts.contract.eq(lot.contract)].iloc[0]
        sign = 1 if ref.optiontype == "C" else -1
        assert lot.fill_price == pytest.approx(
            max(sign * (r.spot_price[lot.timestamp] - ref.strike), 0)
        )
    assert x.option_value.iloc[-1] < 0
    end_adds = model.timestamp.eq(x.index[-1]) & model.log_type_model.eq("add")
    flat = eod(data, model.loc[~end_adds], spec, EQUITY).account_ledger.iloc[-1]
    assert flat.option_value == flat.hedge_units == 0
    assert flat.cash == pytest.approx(flat.nav)
    assert x.nav.iloc[-1] == pytest.approx(100097.52972665917, abs=1e-8)


@pytest.mark.parametrize(
    "change",
    [
        {"initial_deposit_coin": None},
        {"initial_deposit_coin": 0},
        {"initial_deposit_coin": np.inf},
        {"initial_deposit_usd": 1},
        {"trade_level_coin": None},
        {"trade_level_coin": -1},
        {"trade_level_usd": 1},
        {"portfolio_sizing": ss.PortfolioSizing.USD_NAV_LEVEL},
        {"traded_premium_charge": 1},
        {"delta_trc_volume": -0.001},
        {"delta_risk_var_limit": -1},
    ],
)
def test_invalid_account_fails_at_both_replay_boundaries(data, change):
    spec = SPEC._replace(**change)
    with pytest.raises(ValueError):
        crypto(data, spec)
    with pytest.raises(ValueError):
        legacy(data, hand_events(), spec, STRAT, PERIOD)


def test_legacy_level_exception_and_unsupported_static(data):
    spec = SPEC._replace(portfolio_sizing=ss.PortfolioSizing.COIN_NAV_LEVEL)
    with pytest.raises(ValueError, match="fixed trade level"):
        crypto(data, spec)
    crypto(data, spec, historical=True)
    with pytest.raises(NotImplementedError, match="STATIC_PV"):
        crypto(data, SPEC._replace(delta_hedging=ss.DeltaHedging.STATIC_PV))


@pytest.mark.parametrize(
    "name,value", [("lowest_take_profit_delta", 0.1), ("highest_take_profit_deltas", (0.6, 0.7))]
)
def test_unsupported_exit_policy_fails_before_selection_or_replay(data, name, value):
    strategy = STRAT._replace(**{name: value})
    with pytest.raises(NotImplementedError, match=name):
        generate_model_portfolio(data, PERIOD, strategy)
    with pytest.raises(NotImplementedError, match=name):
        legacy(data, hand_events(), SPEC, strategy, PERIOD)


def test_legacy_labels_and_signed_ratios():
    assert Bench.ATM_STRADDLE_LONG.sizes == (1, 1)
    assert "Buy one ATM put and one ATM call" in Bench.ATM_STRADDLE_LONG.description
    for side in ("CALL", "PUT"):
        for direction, sign in [("LONG", 1), ("SHORT", -1)]:
            spread = Bench[f"D25_{side}_SPREAD_{direction}"]
            assert spread.sizes == (-sign, 2 * sign)
            assert "1x2" in spread.description
    assert Bench.D25_RR_LONG.sizes == (-1, 1)
    assert "Sell one 25-delta put and buy one 25-delta call" in Bench.D25_RR_LONG.description
    assert Bench.D25_RR_SHORT.sizes == (1, -1)
    assert "Buy one 25-delta put and sell one 25-delta call" in Bench.D25_RR_SHORT.description


def test_debug_timings_are_opt_in(data, capsys, caplog):
    run_account(data)
    assert capsys.readouterr().out == ""
    with caplog.at_level(logging.DEBUG, logger="vol_trading_strats.backtest"):
        crypto(data)
    assert "backtest_account_portfolio took" in caplog.text


def test_ledger_rejects_individual_and_compensating_errors(data):
    r = crypto(data)
    x = r.account_ledger
    for frame, fields, index in [
        (
            x,
            [
                "option_value",
                "cash",
                "opening_nav",
                "gross_hedge_pnl",
                "gross_option_pnl",
                "premium_cash",
                "execution_pnl",
                "funding",
                "hedge_fee",
                "option_fee",
                "nav",
                "deferred_entry",
            ],
            ROLL,
        ),
        (
            r.model_event_log,
            [
                "allocated_size",
                "num_contracts",
                "position_units",
                "exposure_usd",
                "mark",
                "fill_price",
                "option_fee",
                "premium_cash",
            ],
            0,
        ),
        (
            r.pnl_coin,
            ["portfolio_nav", "cum_delta_pnl", "cum_option_total_pnl", "option_mtm_pnl"],
            OPEN,
        ),
    ]:
        for field in fields:
            old = frame.loc[index, field]
            frame.loc[index, field] = old + 0.01
            with pytest.raises(ArithmeticError):
                r.check_accounting()
            frame.loc[index, field] = old
    r.check_accounting()
    x.loc[ROLL, "option_fee"] += 1
    x.loc[ROLL, "funding"] += 1
    with pytest.raises(ArithmeticError):
        r.check_accounting()


def test_crossed_entry_quote_cannot_supply_a_side_fill():
    data = make_oca_data()
    model = ss.long_calls(data).model_portfolio
    chain = data.chain_ts.copy()
    entry = model.iloc[0]
    mask = chain.exchange_time.eq(entry.timestamp) & chain.contract.eq(entry.contract)
    chain.loc[mask, "bid_price"] = chain.loc[mask, "ask_price"] + 1
    changed = OptionsDataDFs(chain_ts=chain, spot_data=data.spot_data, ticker="DEMO")
    with pytest.raises(ss.ModelPortfolioError, match="two-sided"):
        eod(changed, model, USD._replace(is_trade_at_bid_ask=True))


# Account controls leave the source strategy and the historical ledger alone.
STOP = ss.AccountRiskPolicy(equity_stop=0.05)
UNHEDGED = SPEC._replace(delta_hedging=ss.DeltaHedging.NONE, traded_premium_charge=0.0)


def shock(t=OPEN + H, shift=0.05):
    d = panel()
    mask = d.chain_ts.exchange_time.eq(t)
    for column in ("mark_price", "bid_price", "ask_price"):
        d.chain_ts.loc[mask, column] += shift
    return d


def test_disabled_and_untriggered_stop_have_exact_p2d_parity(data):
    baseline = crypto(data)
    assert baseline.risk_policy is baseline.risk_log is baseline.rejected_events is None
    monitored = crypto(data, risk_policy=STOP)
    for field in ("pnl_coin", "pnl_usd", "account_ledger", "risk", "model_event_log"):
        pd.testing.assert_frame_equal(
            getattr(monitored, field), getattr(baseline, field), check_exact=True
        )
    assert monitored.risk_log.reason.eq("active").all()
    assert monitored.rejected_events.empty
    with pytest.raises(ValueError, match="historical"):
        crypto(data, historical=True, risk_policy=STOP)
    with pytest.raises(TypeError, match="risk_policy"):
        crypto(data, risk_policy={"equity_stop": 0.1})


@pytest.mark.parametrize("loss", [None, True, "0.1", np.nan, np.inf, -0.2, 0, 1, 2])
def test_equity_stop_requires_fraction(loss):
    with pytest.raises(ValueError, match="equity_stop"):
        ss.AccountRiskPolicy(equity_stop=loss)


@pytest.mark.parametrize("option", ["venue_margin", "initial_margin", "maintenance_margin"])
def test_unsupported_margin_and_reentry_are_explicit(option):
    with pytest.raises(NotImplementedError, match="margin"):
        ss.AccountRiskPolicy(equity_stop=0.1, **{option: 0.2})
    with pytest.raises(NotImplementedError, match="reentry"):
        ss.AccountRiskPolicy(equity_stop=0.1, reentry="next_roll")
    with pytest.raises(ValueError, match="reference"):
        ss.AccountRiskPolicy(equity_stop=0.1, reference="future_peak")


def test_forced_side_exit_uses_actual_lots_and_flattens_hedge():
    t = OPEN + H
    d = shock()
    model = hand_events()
    original = model.copy(deep=True)
    spec = SPEC._replace(is_trade_at_bid_ask=True)
    r = crypto(d, spec, model, risk_policy=STOP, record_account_portfolio_history_log=True)
    pd.testing.assert_frame_equal(model, original)
    # Two sold lots open at .03 and .05 and cover at .12 and .14.
    # The first hedge accrues the interval's P&L before being unwound.
    h = 200 * 103 / 101
    pre = 1000 - 20 - 0.4 - h * 0.0003 - 100 + h / 102
    row = r.risk_log.loc[t]
    assert row.reason == "equity_stop" and row.reentry == "never"
    assert row.floor_nav == 950 and row.marked_nav == pytest.approx(pre)
    assert row.forced_lots == 2 and row.execution_pnl == pytest.approx(-60)
    assert row.hedge_change == pytest.approx(-h)
    assert row.hedge_fee == pytest.approx(h * 0.0003)
    assert row.option_fee == pytest.approx(1.3)
    assert row.nav == pytest.approx(pre - 60 - 1.3 - h * 0.0003)
    x = r.account_ledger.loc[t:]
    assert x.gross_option_units.eq(0).all() and x.hedge_units.eq(0).all()
    np.testing.assert_allclose(x.nav, row.nav)
    assert x.funding.eq(0).all() and r.last_portfolio.empty
    assert r.risk_log.loc[t:, "stopped"].all()
    assert r.risk_log.loc[ROLL, "reason"] == "locked"
    exits = r.model_event_log.query("forced")
    assert exits.trade_id.tolist() == ["p1", "c1"]
    assert exits.num_contracts.tolist() == [-1000, -1000]
    assert exits.fill_price.tolist() == pytest.approx([0.12, 0.14])
    assert exits.timestamp.eq(t).all()
    history = r.get_account_portfolio_history_log()
    assert history.loc[history.log_type_account.eq("close_account"), "timestamp"].tolist() == [t, t]
    assert r.rejected_events.rejection_reason.value_counts().to_dict() == {
        "lot_already_closed": 2,
        "reentry_blocked": 2,
        "lot_never_opened": 2,
    }
    r.check_accounting()
    r.risk_log.loc[t, "marked_nav"] += 0.01
    with pytest.raises(ArithmeticError, match="marked equity"):
        r.check_accounting()


def test_funding_on_roll_precedes_replacement_and_closes_once(data):
    rates = pd.Series(0.0, index=data.spot_data.index)
    rates.loc[ROLL] = 1.5
    r = crypto(data, risk_policy=STOP, realized_funding=rates)
    x = r.account_ledger
    prior = x.loc[ROLL - H, "hedge_units"]
    row = r.risk_log.loc[ROLL]
    assert row.funding == pytest.approx(-1.5 * prior)
    assert row.marked_nav == pytest.approx(x.loc[ROLL - H, "nav"] + 100 - 1.5 * prior)
    assert row.marked_nav < row.floor_nav < row.marked_nav - row.funding
    assert row.reason == "equity_stop"
    assert row.hedge_change == pytest.approx(-prior)
    assert row.hedge_fee == pytest.approx(prior * 0.0003)
    assert row.option_fee == row.forced_lots == 0
    assert row.rejected_orders == 2
    assert r.model_event_log.trade_id.tolist() == ["p1", "c1", "p1", "c1"]
    assert (
        r.rejected_events.rejection_reason.tolist()
        == ["stop_on_roll"] * 2 + ["lot_never_opened"] * 2
    )
    assert x.loc[ROLL:, "nav"].nunique() == 1


def test_exact_floor_inclusive_and_reinvested_coin():
    d = shock(shift=0.025)
    spec = UNHEDGED._replace(
        portfolio_sizing=ss.PortfolioSizing.REINVESTED_COIN_LEVEL, trade_level_coin=None
    )
    r = crypto(d, spec, risk_policy=STOP)
    row = r.risk_log.loc[OPEN + H]
    assert row.marked_nav == row.floor_nav == 950 and row.stopped
    flat = r.account_ledger.iloc[-1]
    assert flat.invested == flat.nav == 950
    assert flat.cash == flat.option_value == 0


def test_peak_uses_prior_closes_only_and_differs_from_initial_deposit():
    d = shock(shift=-0.03)
    peak = crypto(d, UNHEDGED, risk_policy=STOP)
    fixed = crypto(
        d, UNHEDGED, risk_policy=ss.AccountRiskPolicy(equity_stop=0.05, reference="initial_deposit")
    )
    t = OPEN + 8 * H
    assert peak.risk_log.loc[OPEN + H, "reference_nav"] == 1000
    assert peak.risk_log.loc[t, "reference_nav"] == 1060
    assert peak.risk_log.loc[t, "marked_nav"] == 1000
    assert peak.risk_log.loc[t, "stopped"]
    assert fixed.risk_log.reference_nav.eq(1000).all()
    assert not fixed.risk_log.stopped.any()


def test_missing_exit_quote_on_funding_gap_cannot_use_a_carried_mark(data):
    rates = pd.Series(0.0, index=data.spot_data.index)
    rates.loc[OPEN + 16 * H] = 0.8
    with pytest.raises(ss.ModelPortfolioError, match="missing current exit quote") as exc:
        crypto(data, risk_policy=STOP, realized_funding=rates, max_stale_option_sessions=3)
    assert exc.value.rejections.timestamp.eq(OPEN + 16 * H).all()
    assert exc.value.rejections.log_type_model.eq("close").all()


@pytest.mark.parametrize("problem", ["missing", "stale", "future", "duplicate", "side"])
def test_forced_quote_must_be_current_and_executable(problem):
    d = shock(shift=0.10)
    q = d.chain_ts.copy()
    t = OPEN + H
    mask = q.exchange_time.eq(t) & q.contract.eq("BTC-20240112-C-100")
    if problem == "missing":
        q = q.loc[~mask]
    elif problem == "duplicate":
        q = pd.concat([q, q.loc[mask]])
    elif problem == "side":
        q.loc[mask, "ask_price"] = np.nan
    else:
        q["quote_time"] = q.exchange_time
        q.loc[mask, "quote_time"] = t - H if problem == "stale" else t + H
    changed = OptionsDataDFs(chain_ts=q.reset_index(drop=True), spot_data=d.spot_data, ticker="BTC")
    with pytest.raises(ss.ModelPortfolioError, match="Equity stop") as exc:
        crypto(
            changed,
            SPEC._replace(is_trade_at_bid_ask=True),
            risk_policy=STOP,
            max_stale_option_sessions=1,
        )
    assert exc.value.rejections.trade_id.tolist() == ["p1", "c1"]


def test_existing_hedge_must_pay_funding_before_exit_and_ignore_band(monkeypatch):
    d = panel()
    rates = pd.Series(0.0, index=d.spot_data.index)
    rates.loc[OPEN + H] = 0.5
    # Permit entry but set the ordinary hedge band wide enough to suppress
    # the next adjustment, forcing the stop to override that decision.
    import qis

    vol = pd.Series(0.0, index=d.spot_data.index)
    vol.loc[OPEN] = 1.0
    monkeypatch.setattr(qis, "compute_ewm_vol", lambda **kwargs: vol)
    r = crypto(
        d, SPEC._replace(delta_risk_var_limit=0.01), risk_policy=STOP, realized_funding=rates
    )
    x = r.account_ledger
    assert x.loc[OPEN, "hedge_units"] > 0
    assert x.loc[OPEN + H, "funding"] == pytest.approx(-0.5 * x.loc[OPEN, "hedge_units"])
    assert x.loc[OPEN + H, "hedge_units"] == 0
    assert x.loc[OPEN + H, "hedge_fee"] == pytest.approx(x.loc[OPEN, "hedge_fee"])


def test_order_cost_limit_is_atomic_including_projected_hedge(data):
    # 0.50 of option fee alone would fit. Net hedge turnover adds ~0.061.
    rules = ss.AccountRiskPolicy(equity_stop=0.00054)
    r = crypto(data, risk_policy=rules)
    assert r.model_event_log.empty
    assert r.risk_log.loc[OPEN, "projected_nav"] == pytest.approx(999.438811881188)
    assert r.risk_log.loc[OPEN, "reason"] == "entry_cost_limit"
    assert r.risk_log.rejected_orders.sum() == 8
    assert not r.risk_log.stopped.any()
    assert r.account_ledger.nav.eq(1000).all()
    assert (
        r.account_ledger[["option_fee", "hedge_fee", "funding", "execution_pnl"]].eq(0).all().all()
    )
    # The second roll has lower delta. Its fee is ~0.545 versus ~0.561
    # for the first roll, so the same allocation fits a 0.55 budget.
    r = crypto(data, risk_policy=ss.AccountRiskPolicy(equity_stop=0.00055))
    assert r.risk_log.loc[ROLL, "projected_nav"] > 999.45
    assert r.model_event_log.trade_id.tolist() == ["p2", "c2", "p2", "c2"]
    assert r.rejected_events.trade_id.tolist() == ["p1", "c1", "p1", "c1"]


def test_usd_early_equity_stop_uses_live_quote_and_share_hedge():
    data = prepare_options_data_for_backtest(_equity_eod_options_data(), settlement_policy=EQUITY)
    model = generate_model_portfolio(
        data,
        data.get_start_end_date(),
        Bench.ATM_STRADDLE_SHORT,
        is_apply_open_interest_filter=False,
        portfolio_event_freq="B",
        hour_offset=23,
    )
    t = model.timestamp.min() + pd.offsets.BDay(1)
    chain = data.chain_ts.copy()
    mask = chain.exchange_time.eq(t)
    chain.loc[mask, "mark_price"] += 10
    changed = OptionsDataDFs(chain_ts=chain, spot_data=data.spot_data, ticker="DEMO")
    spec = USD._replace(delta_hedging=ss.DeltaHedging.DYNAMIC, delta_trc_volume=0.001)
    r = eod(changed, model, spec, EQUITY, risk_policy=ss.AccountRiskPolicy(equity_stop=0.01))
    row = r.risk_log.loc[t]
    assert row.reason == "equity_stop" and row.forced_lots == 2
    assert r.model_event_log.query("forced").fill_price.gt(10).all()
    assert r.account_ledger.loc[t, "hedge_units"] == 0
    assert r.account_ledger.loc[t, "cash"] == pytest.approx(row.nav)
    assert r.risk_log.loc[t:, "stopped"].all()


def test_blocked_orders_do_not_need_future_quotes():
    d = shock()
    chain = d.chain_ts.loc[d.chain_ts.exchange_time <= OPEN + H].copy()
    short = OptionsDataDFs(chain_ts=chain, spot_data=d.spot_data, ticker="BTC")
    stopped = crypto(short, risk_policy=STOP)
    full = crypto(d, risk_policy=STOP)
    pd.testing.assert_frame_equal(stopped.model_event_log, full.model_event_log, check_exact=True)
    pd.testing.assert_frame_equal(stopped.pnl_coin, full.pnl_coin, check_exact=True)
    assert len(stopped.rejected_events) == 6
    # Without a breach, the scheduled quote remains mandatory.
    with pytest.raises(ss.ModelPortfolioError, match="Missing"):
        crypto(short, risk_policy=ss.AccountRiskPolicy(equity_stop=0.9))


def test_stop_on_roll_never_touches_rejected_replacement_quotes():
    d = panel()
    rates = pd.Series(0.0, index=d.spot_data.index)
    rates.loc[ROLL] = 1.5
    mask = d.chain_ts.expiry.eq(ROLL)
    changed = OptionsDataDFs(
        chain_ts=d.chain_ts.loc[mask].copy(), spot_data=d.spot_data, ticker="BTC"
    )
    r = crypto(changed, risk_policy=STOP, realized_funding=rates)
    assert r.risk_log.loc[ROLL, "reason"] == "equity_stop"
    assert (
        r.rejected_events.rejection_reason.tolist()
        == ["stop_on_roll"] * 2 + ["lot_never_opened"] * 2
    )


def test_equity_expiry_and_index_accounts_have_no_breach_parity():
    index = make_oca_data()
    log = ss.iron_condors(index).model_portfolio
    a = eod(index, log)
    b = eod(index, log, risk_policy=STOP)
    pd.testing.assert_frame_equal(a.account_ledger, b.account_ledger, check_exact=True)
    equity = prepare_options_data_for_backtest(_equity_eod_options_data(), settlement_policy=EQUITY)
    model = generate_model_portfolio(
        equity,
        equity.get_start_end_date(),
        Bench.ATM_STRADDLE_SHORT,
        is_apply_open_interest_filter=False,
        portfolio_event_freq="B",
        hour_offset=23,
    )
    a = eod(equity, model, USD, EQUITY)
    b = eod(equity, model, USD, EQUITY, risk_policy=STOP)
    pd.testing.assert_frame_equal(a.account_ledger, b.account_ledger, check_exact=True)


def test_rebalance_through_floor_forces_flat_instead_of_trading_twice():
    d = panel()
    t = OPEN + H
    # The new delta target would cost more than the remaining risk budget.
    d.chain_ts.loc[d.chain_ts.exchange_time.eq(t), "delta"] = 0.95
    spec = SPEC._replace(delta_trc_volume=0.01)
    r = crypto(d, spec, risk_policy=ss.AccountRiskPolicy(equity_stop=0.01))
    row = r.risk_log.loc[t]
    assert row.marked_nav > row.floor_nav >= row.rebalance_nav
    assert row.reason == "hedge_cost_limit" and row.forced_lots == 2
    assert row.hedge_fee == pytest.approx(r.account_ledger.loc[OPEN, "hedge_units"] * 0.01)
    assert r.account_ledger.loc[t, "hedge_units"] == 0
    assert row.nav == pytest.approx(row.marked_nav - row.hedge_fee - 0.5)


def test_forced_repeated_ticker_closes_whole_signed_package():
    d = shock(shift=0.1)
    orders = hand_events().iloc[:4].copy()
    orders["contract"] = "BTC-20240112-P-100"
    orders["allocated_size"] = [-2.0, 1.0, -2.0, 1.0]
    orders["package_id"] = "p"
    orders["leg_id"] = ["short", "long"] * 2
    orders["roll_id"] = 1
    spec = UNHEDGED._replace(is_trade_at_bid_ask=True)
    r = crypto(d, spec, orders, risk_policy=ss.AccountRiskPolicy(equity_stop=0.1))
    exits = r.model_event_log.query("forced")
    assert exits.leg_id.tolist() == ["short", "long"]
    assert exits.position_units.tolist() == [-2000, 1000]
    assert exits.fill_price.tolist() == pytest.approx([0.17, 0.13])
    assert r.account_ledger.nav.iloc[-1] == pytest.approx(780.0)
    assert r.account_ledger.gross_option_units.iloc[-1] == 0


def test_funding_gap_under_stop_keeps_held_quote_if_safe(data):
    rates = pd.Series(0.0, index=data.spot_data.index)
    rates.loc[OPEN + 16 * H] = 0.001
    a = crypto(data, USD._replace(delta_hedging=ss.DeltaHedging.DYNAMIC), realized_funding=rates)
    b = crypto(
        data,
        USD._replace(delta_hedging=ss.DeltaHedging.DYNAMIC),
        realized_funding=rates,
        risk_policy=STOP,
    )
    pd.testing.assert_frame_equal(a.account_ledger, b.account_ledger, check_exact=True)
    assert b.risk_log.loc[OPEN + 16 * H, "funding"] != 0
    assert not b.risk_log.stopped.any()
