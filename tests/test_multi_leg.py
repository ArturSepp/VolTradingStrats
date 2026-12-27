"""Independent prices, identities, temporal invariants and replay for the public engine."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import vol_trading_strats as ss
from tests.inverse_case import panel
from tests.test_long_calls import _chain
from tests.test_model_portfolio import replay

DAY = pd.Timedelta(days=1)
SEED = pd.Timestamp("2024-01-01 23:00", tz="UTC")
ENTRY = SEED + DAY
EXIT = SEED + 31 * DAY
BAND = {"target": 0.25, "min": 0.20, "max": 0.30}
RR = [ss.Leg("C", 1, delta=BAND), ss.Leg("P", -1, delta=BAND)]
ATM = [ss.Leg("P", 1, atm=True), ss.Leg("C", 1, atm=True)]
RATIO = [ss.Leg("C", 1, delta=BAND), ss.Leg("C", -2, anchor=1, offset=5)]
CONDOR = [
    ss.Leg("P", 1, strike=90),
    ss.Leg("P", -1, anchor=1, offset=5),
    ss.Leg("C", -1, anchor=2, offset=10),
    ss.Leg("C", 1, anchor=3, offset=5),
]


def chain(expiries=(61,), days=(0, 1, 31)):
    rows = []
    # strike, call delta, call entry/exit, put entry/exit
    for k, delta, c0, c1, p0, p1 in [
        (90, 0.90, 11, 12, 1, 0.25),
        (95, 0.75, 8, 9, 2, 1),
        (100, 0.50, 5, 7, 5, 2),
        (105, 0.25, 2, 4, 7, 5),
        (110, 0.10, 1, 1.5, 12, 10),
    ]:
        for expiry in expiries:
            for day in days:
                if day >= expiry:
                    continue
                for right, signed, initial, final in [
                    ("C", delta, c0, c1),
                    ("P", delta - 1, p0, p1),
                ]:
                    mark = initial if expiry - day > 30 else final
                    rows.append(
                        {
                            "exchange_time": SEED + day * DAY,
                            "expiry": SEED + expiry * DAY,
                            "contract": f"{right}{k}-{expiry}",
                            "strike": k,
                            "optiontype": right,
                            "delta": signed,
                            "forward_price": 100.0,
                            "bid_price": mark - 0.125,
                            "ask_price": mark + 0.125,
                            "mark_price": mark,
                            "underlying_index": "TEST",
                        }
                    )
    return pd.DataFrame(rows)


def study(frame, legs, **kwargs):
    return ss.multi_leg(SimpleNamespace(chain_ts=frame), legs=legs, **kwargs)


def test_p2a_single_call_and_generic_constructor_agree_in_all_five_views():
    data = SimpleNamespace(chain_ts=_chain())
    band = {"target": 0.30, "min": 0.20, "max": 0.40}
    args = {"max_entry_dte": 60, "exit_dte": 30, "dte_interval": 7, "min_bid_ask": 0.10}
    original = ss.long_calls(data, leg1_delta=band, **args)
    custom = ss.multi_leg(data, legs=[ss.Leg("C", 1, delta=band)], **args)
    for name in ("summary", "opportunities", "portfolio_options", "model_portfolio"):
        pd.testing.assert_frame_equal(
            getattr(original, name), getattr(custom, name), check_exact=True
        )
    assert custom.contracts == original.contracts == ["narrow", "later"]
    assert custom.model_portfolio.trade_id.tolist() == ["LC1", "LC1", "LC2", "LC2"]


@pytest.mark.parametrize(
    "legs, contracts, sizes, initial, final, pnl",
    [
        ([ss.Leg("C", 1, delta=BAND)], ["C105-61"], [1], 2, 4, 2),
        (ATM, ["P100-61", "C100-61"], [1, 1], 10, 9, -1),
        (RATIO, ["C105-61", "C110-61"], [1, -2], 0, 1, 1),
        (RR, ["C105-61", "P95-61"], [1, -1], 0, 3, 3),
        (CONDOR, ["P90-61", "P95-61", "C105-61", "C110-61"], [1, -1, -1, 1], -2, -3.25, -1.25),
    ],
    ids=["call", "joint-atm", "ratio-1x2", "risk-reversal", "iron-condor"],
)
def test_hand_priced_packages(legs, contracts, sizes, initial, final, pnl):
    frame = chain()
    original = frame.copy(deep=True)
    r = study(frame, legs, min_bid_ask=0.10, quote_unit="USD/share")
    pd.testing.assert_frame_equal(frame, original)
    assert r.contracts == contracts
    assert len(r.opportunities) == 1
    row = r.opportunities.iloc[0]
    assert row.selected and row.entry_time == ENTRY and row.exit_time == EXIT
    assert row.entry_value == initial and row.exit_value == final and row.mark_pnl == pnl
    assert row.quote_unit == "USD/share"
    assert r.summary.closed.sum() == 1 and r.summary.unresolved.sum() == 0
    assert r.portfolio_options.ratio.tolist() == sizes
    assert r.portfolio_options.quote_time.eq(ENTRY).all()
    assert r.portfolio_options.package_id.eq(row.package_id).all()
    log = r.model_portfolio
    assert log.log_type_model.tolist() == ["add"] * len(legs) + ["close"] * len(legs)
    assert log.contract.tolist() == contracts * 2
    assert log.allocated_size.tolist() == sizes * 2
    assert log.trade_id.nunique() == len(legs)
    if len(legs) == 1:
        assert row.mark_return == 4 / 2 - 1
        assert tuple(log) == ss.MODEL_PORTFOLIO_COLUMNS
    else:
        assert pd.isna(row.mark_return) and r.summary.mean_mark_return.isna().all()
        assert list(log) == [*ss.MODEL_PORTFOLIO_COLUMNS, "package_id", "leg_id", "roll_id"]
        measured = study(frame, legs, capital=20)
        assert measured.summary.median_mark_return.iloc[0] == pytest.approx(pnl / 20)
        pd.testing.assert_frame_equal(log, measured.model_portfolio)


def test_quote_units_floors_spreads_signed_delta_and_small_debit():
    frame = chain()
    study_usd = study(frame, RR, min_spread=0.25, max_spread=0.25)
    assert study_usd.portfolio_options.delta.tolist() == [0.25, -0.25]
    assert study_usd.portfolio_options.target_delta.tolist() == [0.25, 0.25]
    assert study(frame, RR, min_bid_ask=1.875).contracts == []
    assert study(frame, RR, min_spread=0.26).contracts == []
    assert study(frame, RR, max_spread=0.24).contracts == []
    frame.loc[(frame.contract == "C105-61") & (frame.exchange_time == ENTRY), "mark_price"] += 1e-10
    debit = study(frame, RR).opportunities.iloc[0]
    assert 0 < debit.entry_value < 1e-8 and pd.isna(debit.mark_return)
    for col in ("ask_price", "mark_price", "bid_price"):
        frame[col] /= 100
    coins = study(frame, RR, quote_unit="BTC", min_bid_ask=0.01, capital=0.2)
    assert coins.opportunities.quote_unit.tolist() == ["BTC"]
    assert coins.opportunities.mark_pnl.iloc[0] == pytest.approx(0.03)
    assert coins.opportunities.mark_return.iloc[0] == pytest.approx(0.15)
    assert study(frame, RR, min_bid_ask=0.10).contracts == []


def test_joint_solution_skips_unavailable_wing_and_keeps_fallback_reason():
    frame = chain()
    frame = frame.loc[frame.contract != "C110-61"]
    wider = {"min": 0.20, "max": 0.60, "target": 0.25}
    legs = [ss.Leg("C", 1, delta=wider), ss.Leg("C", -1, anchor=1, offset=5)]
    results = study(frame, legs)
    assert results.contracts == ["C100-61", "C105-61"]
    assert results.portfolio_options.iloc[0].fallback_reason == "joint_constraints"
    assert results.portfolio_options.iloc[1].target_strike == 105
    # A joint straddle chooses a common quoted strike, with total spread breaking the tie.
    frame = frame.loc[frame.contract != "C100-61"].copy()
    frame.loc[frame.contract == "P95-61", "ask_price"] += 0.5
    assert study(frame, ATM).contracts == ["P105-61", "C105-61"]
    observed = frame.drop(columns="forward_price").assign(index_price=105)
    assert study(observed, ATM).portfolio_options.fallback_reason.eq("index_price").all()
    unable = study(observed.drop(columns="index_price"), ATM)
    assert unable.rejections.reason.tolist() == ["missing_atm_reference"]


def test_tie_breakers_and_thin_grid_reject_whole_structure():
    frame = chain()
    extra = frame.loc[frame.contract == "C105-61"].assign(contract="AA")
    tied = pd.concat([frame, extra])
    assert study(tied, RR).contracts == ["AA", "P95-61"]
    tied.loc[tied.contract == "AA", "ask_price"] += 0.5
    assert study(tied, RR).contracts == ["C105-61", "P95-61"]
    # Distinct strikes are mandatory even when two tickers quote the same strike.
    collision = study(tied, [ss.Leg("C", 1, delta=BAND), ss.Leg("C", -1, delta=BAND)])
    assert collision.rejections.reason.tolist() == ["no_joint_strike_solution"]
    assert collision.opportunities.empty and collision.model_portfolio.empty
    assert collision.contracts == []
    missing = study(frame.loc[frame.contract != "C110-61"], CONDOR)
    assert missing.rejections.reason.tolist() == ["no_joint_strike_solution"]
    broken = frame.copy()
    broken.loc[broken.contract == "P95-61", "ask_price"] = 0.1
    assert study(broken, RR).rejections.reason.tolist() == ["no_eligible_quote_leg_2"]
    # No mixing strikes across expiry groups.
    split = chain(expiries=(50, 61))
    split = split.loc[~split.contract.isin(["P95-61", "C105-50"])]
    assert study(split, RR).contracts == []


def test_opposite_only_slices_still_record_an_entry_failure_or_missing_exit():
    frame = chain()
    no_calls = study(frame.loc[frame.optiontype == "P"], RATIO)
    assert no_calls.rejections.reason.tolist() == ["no_eligible_quote_leg_1"]
    assert no_calls.model_portfolio.empty
    gap = study(frame.loc[(frame.exchange_time != EXIT) | (frame.optiontype == "P")], RATIO)
    assert gap.portfolio_options.status.eq("missing_exit").all()
    with pytest.raises(ValueError, match="Missing scheduled exit"):
        _ = gap.model_portfolio


def test_accidental_coincidence_is_not_an_explicit_repeat():
    legs = [ss.Leg("C", 1, strike=95), ss.Leg("C", -2, strike=100)]
    with pytest.raises(ValueError, match="zero-offset anchor"):
        study(chain(), [*legs, ss.Leg("C", 1, anchor=1, offset=5)])
    intentional = study(chain(), [*legs, ss.Leg("C", 1, anchor=2)])
    assert intentional.contracts == ["C95-61", "C100-61", "C100-61"]
    assert intentional.model_portfolio.trade_id.nunique() == 3


def test_strike_order_wings_and_equal_width_butterfly():
    frame = chain()
    wings = [ss.Leg("P", 1, delta=BAND), ss.Leg("C", 1, delta=BAND)]
    assert study(frame, wings).portfolio_options.strike.tolist() == [95, 105]
    wrong = {"min": 0.7, "target": 0.75, "max": 0.8}
    assert study(frame, [ss.Leg("C", 1, delta=wrong), ss.Leg("P", 1, delta=wrong)]).contracts == []
    fly = [
        ss.Leg("C", 1, strike=95),
        ss.Leg("C", -2, anchor=1, offset=5),
        ss.Leg("C", 1, anchor=2, offset=5),
    ]
    assert study(frame, fly).contracts == ["C95-61", "C100-61", "C105-61"]
    down = [ss.Leg("P", 1, strike=95), ss.Leg("P", -1, anchor=1, offset=-5)]
    assert study(frame, down, strike_order="descending").contracts == ["P95-61", "P90-61"]


def test_shuffle_truncation_expiry_roll_and_future_marks():
    frame = chain(expiries=(50, 61, 91), days=(0, 1, 2, 20, 31, 32, 61))
    full = study(frame, RR)
    assert full.contracts == ["C105-61", "P95-61", "C105-91", "P95-91"]
    assert full.opportunities.selected.sum() == 2
    assert full.opportunities.package_id.is_unique
    assert full.opportunities.entry_dte.between(31, 60).all()
    log = full.model_portfolio
    assert log.loc[log.timestamp == EXIT, "log_type_model"].tolist() == ["close"] * 2 + ["add"] * 2
    shuffled = study(frame.sample(frac=1, random_state=4), RR)
    for name in ("summary", "opportunities", "portfolio_options", "model_portfolio", "rejections"):
        pd.testing.assert_frame_equal(
            getattr(full, name), getattr(shuffled, name), check_exact=True
        )
    for cutoff in sorted(frame.exchange_time.unique()):
        earlier = study(frame.loc[frame.exchange_time <= cutoff], RR)
        expected = log.loc[log.timestamp <= cutoff].reset_index(drop=True)
        pd.testing.assert_frame_equal(
            earlier.model_portfolio, expected, check_dtype=bool(len(expected))
        )
        if cutoff == ENTRY:
            assert earlier.portfolio_options.status.eq("open").all()
    later = frame.copy()
    later.loc[(later.exchange_time == EXIT) & (later.contract == "C105-61"), "mark_price"] += 1
    changed = study(later, RR)
    pd.testing.assert_frame_equal(log, changed.model_portfolio)
    assert changed.portfolio_options.mark_pnl.iloc[0] == full.portfolio_options.mark_pnl.iloc[0] + 1
    missing = study(frame.loc[~((frame.exchange_time == EXIT) & (frame.contract == "P95-61"))], RR)
    assert missing.contracts == ["C105-61", "P95-61"]
    assert missing.summary.missing_exit.sum() > 0
    assert missing.portfolio_options.status.eq("missing_exit").all()
    with pytest.raises(ValueError, match="Missing scheduled exit"):
        _ = missing.model_portfolio


def test_policy_sees_only_the_current_session_while_flat_and_scales_orders():
    frame = chain(expiries=(50, 61), days=(0, 1, 2, 20, 31))
    visited = []

    def signal(timestamp, choices):
        visited.append(timestamp)
        assert choices.entry_time.eq(timestamp).all()
        assert not set(choices).intersection(
            {"status", "exit_time", "exit_mark", "mark_pnl", "mark_return"}
        )
        if timestamp != ENTRY + DAY:
            return None
        return choices.iloc[-1].package_id, 2.5

    result = study(frame, RR, policy=signal)
    assert visited == [ENTRY, ENTRY + DAY, SEED + 20 * DAY]
    assert result.contracts == ["C105-50", "P95-50"]
    assert result.portfolio_options.ratio.tolist() == [1, -1]
    assert result.model_portfolio.allocated_size.tolist() == [2.5, -2.5] * 2
    assert study(frame, RR, policy=lambda t, c: None).model_portfolio.empty
    with pytest.raises(ValueError, match="unavailable"):
        study(frame, RR, policy=lambda t, c: ("future", 1))
    with pytest.raises(ValueError, match="positive"):
        study(frame, RR, policy=lambda t, c: (c.package_id.iloc[0], 0))


def test_live_lot_identity_and_grouping_do_not_change_account_nav():
    data = panel()
    first = ss.Leg("C", 1, strike=100)
    duplicate = ss.Leg("C", 2, anchor=1)
    rules = {"max_entry_dte": 7, "exit_dte": 1}
    base = ss.multi_leg(data, legs=[first, duplicate], **rules)
    grouped = ss.multi_leg(data, legs=[first, duplicate], dte_interval=1, **rules)
    combined = ss.multi_leg(data, legs=[ss.Leg("C", 3, strike=100)], **rules)
    assert len(grouped.summary) > len(base.summary)
    assert base.contracts == [c for c in combined.contracts for _ in range(2)]
    assert base.model_portfolio.trade_id.nunique() == 4
    pd.testing.assert_frame_equal(base.model_portfolio, grouped.model_portfolio)
    original = replay(data, base.model_portfolio)
    regrouped = replay(data, grouped.model_portfolio)
    net = replay(data, combined.model_portfolio)
    pd.testing.assert_frame_equal(original.model_event_log, regrouped.model_event_log)
    pd.testing.assert_frame_equal(original.pnl_coin, regrouped.pnl_coin, check_exact=True)
    np.testing.assert_allclose(
        original.pnl_coin.portfolio_nav, net.pnl_coin.portfolio_nav, rtol=0, atol=1e-10
    )


@pytest.mark.parametrize(
    "values",
    [
        {"right": "X", "strike": 100},
        {"ratio": 0, "strike": 100},
        {"ratio": np.inf, "strike": 100},
        {"ratio": True, "strike": 100},
        {"strike": -1},
        {"strike": 10, "offset": 1},
        {"atm": True, "delta": BAND},
        {"delta": {"target": -0.25, "min": 0, "max": 1}},
        {"delta": {"min": 0.1, "max": 0.5}},
        {"anchor": 0},
        {"anchor": 1, "offset": np.nan},
        {},
    ],
)
def test_reject_ambiguous_or_invalid_leg(values):
    with pytest.raises(ValueError):
        ss.Leg(**({"right": "P", "ratio": 1} | values))


def test_reject_invalid_structures_clocks_and_chain_identity():
    frame = chain()
    invalid = [
        [],
        [ss.Leg("P", 1, anchor=1)],
        [ss.Leg("C", 1, atm=True), ss.Leg("C", -1, anchor=2)],
        [ss.Leg("C", 1, strike=100), ss.Leg("C", -1, strike=100)],
        [ss.Leg("C", 1, strike=100), ss.Leg("C", -1, anchor=1, offset=-5)],
        [ss.Leg("C", 1, strike=95), ss.Leg("P", -1, strike=105)],
    ]
    for legs in invalid:
        with pytest.raises(ValueError):
            study(frame, legs)
    with pytest.raises(TypeError):
        ss.Leg("C", 1, strike=100, expiry=SEED + 31 * DAY)
    for bad in (0, -1, np.inf, np.nan):
        with pytest.raises(ValueError):
            study(frame, RR, capital=bad)
    with pytest.raises(ValueError, match="one underlying"):
        study(pd.concat([frame, frame.assign(underlying_index="OTHER")]), RR)
    with pytest.raises(ValueError, match="time zone"):
        study(frame.assign(exchange_time=frame.exchange_time.dt.tz_localize(None)), RR)
    with pytest.raises(ValueError, match="one quote"):
        study(pd.concat([frame, frame.iloc[:1]]), RR)
    changed = frame.copy()
    changed.loc[0, "expiry"] += DAY
    with pytest.raises(ValueError, match="one expiry"):
        study(changed, RR)
    with pytest.raises(ValueError, match="Future"):
        study(frame.assign(source_timestamp=frame.exchange_time + DAY), RR)
    assert study(frame.iloc[:0], RR).model_portfolio.empty
