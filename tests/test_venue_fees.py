"""Independently price signed inverse option fees in coin and USD at UTC postings."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from option_chain_analytics import OptionsDataDFs

import vol_trading_strats as vts
from vol_trading_strats.backtest.inverse import FLOWS, Ledger
from vol_trading_strats.synthetic import inverse_panel

Market = tuple[OptionsDataDFs, pd.DataFrame]
BOOK = "Short Straddle"
WEIGHTS = {"ATM C": -1.0, "ATM P": -1.0}
HOUR = pd.Timedelta(hours=1)


@pytest.fixture(scope="module")
def market() -> Market:
    return inverse_panel()


@pytest.fixture(scope="module")
def costs() -> vts.Costs:
    return vts.Costs(
        vts.Price.MARK,
        vts.Price.MID,
        0.0,
        0.0005,
        underlying_rate=0.0003,
        delivery_rate=0.00015,
        premium_cap=0.125,
    )


def _replay(
    market: Market,
    costs: vts.Costs,
    *,
    usd: bool = False,
    liquidate: bool = True,
    books: dict[str, dict[str, float]] | None = None,
) -> Ledger:
    data, orders = market
    result = vts.backtest_inverse(
        data,
        orders,
        books or {BOOK: WEIGHTS},
        costs,
        vts.Funding.TARGET,
        usd=usd,
        liquidate=liquidate,
    )
    result.check()
    return result


def _through(market: Market, rolls: int, *, short: bool = False) -> Market:
    data, orders = market
    end = orders.expiry.iloc[rolls - 1]
    if short:
        end -= HOUR
    sample = OptionsDataDFs(
        chain_ts=data.chain_ts.loc[data.chain_ts.exchange_time <= end],
        spot_data=data.spot_data.loc[:end],
        ticker="SIM",
    )
    return sample, orders.iloc[:rolls]


def test_legacy_defaults_and_positional_contract(market: Market) -> None:
    args = (vts.Price.SIDE, vts.Price.MID, 0.005, 0.0005)
    legacy = vts.Costs(*args)
    explicit = vts.Costs(
        *args,
        underlying_rate=0.0,
        delivery_rate=0.0,
        premium_cap=None,
    )
    assert legacy == explicit
    with pytest.raises(TypeError):
        vts.Costs(*args, 0.001)
    assert FLOWS == (
        "option", "entry_vs_mark", "option_fee", "perp", "execution", "hedge_fee", "funding"
    )
    sample = _through(market, 2)
    a, b = _replay(sample, legacy), _replay(sample, explicit)
    for name in ("hourly", "rolls", "positions"):
        pd.testing.assert_frame_equal(getattr(a, name), getattr(b, name), check_exact=True)


@pytest.mark.parametrize("field", ["premium_rate", "hedge_rate", "underlying_rate", "delivery_rate"])
@pytest.mark.parametrize("bad", [-0.01, np.inf, np.nan, True])
def test_rate_validation(costs: vts.Costs, field: str, bad: float) -> None:
    with pytest.raises(ValueError, match=field):
        replace(costs, **{field: bad})


@pytest.mark.parametrize("bad", [0.0, -0.5, 1.01, np.inf, np.nan, True])
def test_cap_validation(costs: vts.Costs, bad: float) -> None:
    with pytest.raises(ValueError, match="premium_cap"):
        replace(costs, premium_cap=bad)


def test_entry_limit_uses_fee_base_and_only_caps_flat_term(costs: vts.Costs) -> None:
    mark = np.array([0.05, 0.008])
    bid = np.array([0.02, 0.0005])
    ask = np.array([0.04, 0.0015])
    fill, fees = costs.option(-1.0, mark, bid, ask)
    np.testing.assert_array_equal(fill, mark)
    np.testing.assert_allclose(fees, [-0.0003, -0.000125], rtol=0, atol=1e-12)
    combined = replace(costs, premium_rate=0.02)
    _, fees = combined.option(np.array([2.0, -3.0]), mark, bid, ask)
    np.testing.assert_allclose(
        fees,
        [-2 * (0.0003 + 0.02 * 0.03), -3 * (0.000125 + 0.02 * 0.001)],
        rtol=0,
        atol=1e-12,
    )
    assert replace(costs, premium_cap=1.0).option(-1, 0.01, 0.01, 0.01)[1] == -0.0003


def _intrinsic(right: str, strike: float, spot: float) -> float:
    """Coin settlement per underlying unit, determined at the expiry index."""
    payoff = spot - strike if right == "C" else strike - spot
    return max(0.0, payoff) / spot


@pytest.mark.parametrize("usd", [False, True])
def test_sixty_roll_reference(market: Market, costs: vts.Costs, usd: bool) -> None:
    data, orders = market
    result = _replay(market, costs, usd=usd)
    spot = data.spot_data.index_price
    quotes = data.chain_ts.set_index(["exchange_time", "contract"])
    expected = pd.Series(0.0, index=spot.index)
    totals = pd.Series(0.0, index=orders.entry)
    binding = set()
    assert len(result.positions) == 120
    for lot in result.positions.itertuples():
        quote = quotes.loc[(lot.entry, lot.contract)]
        assert quote.expiry == lot.expiry
        mid = (quote.bid_price + quote.ask_price) / 2
        value = _intrinsic(quote.optiontype, quote.strike, spot.at[lot.expiry])
        entry = -abs(lot.quantity) * min(0.0003, mid / 8)
        delivery = -abs(lot.quantity) * min(0.00015, value / 8)
        if 0 < value / 8 < 0.00015:
            binding.add(lot.entry)
        if usd:
            entry *= spot.at[lot.entry]
            delivery *= spot.at[lot.expiry]
        assert lot.fee == pytest.approx(entry, abs=1e-12)
        expected.at[lot.entry] += entry
        expected.at[lot.expiry] += delivery
        totals.at[lot.entry] += entry + delivery

    assert orders.entry.iloc[22] in binding
    actual = result.rolls.set_index("entry").option_fee
    assert actual.index.equals(totals.index)
    assert actual.iloc[22] == pytest.approx(totals.iloc[22], abs=1e-12), "roll 23 delivery cap"
    np.testing.assert_allclose(actual, totals, rtol=0, atol=1e-12)
    pd.testing.assert_series_equal(
        result.hourly.option_fee[BOOK],
        expected,
        check_names=False,
        rtol=0,
        atol=1e-12,
    )
    if not usd:
        first = orders.iloc[0]
        assert round(spot.at[first.expiry], 4) == 101.2725
        assert quotes.loc[(first.entry, first["ATM C"]), "strike"] == 100
        assert quotes.loc[(first.entry, first["ATM P"]), "strike"] == 100
        assert expected.iloc[0] == pytest.approx(-0.0006, abs=1e-12)
        assert actual.iloc[0] == pytest.approx(-0.00075, abs=1e-12)


def _first_equity(data: OptionsDataDFs, expiry: pd.Timestamp, usd: bool) -> float:
    """Rebuild the first week's equity from quotes and scalar hedge cash flows.

    Both weights are -1 per unit of opening coin equity. Convert the option
    cash flows at their own indices. At the shared hour the hedge carries
    through the roll and the expiring target for funding is flat.
    """
    spot = data.spot_data.index_price
    start = spot.index[0]
    opening_fx = spot.at[start] if usd else 1.0
    closing_fx = spot.at[expiry] if usd else 1.0
    quantity = -1.0 / opening_fx
    quotes = data.chain_ts.loc[data.chain_ts.expiry == expiry]
    equity = 1.0
    for leg in quotes.loc[quotes.exchange_time == start].itertuples():
        value = _intrinsic(leg.optiontype, leg.strike, spot.at[expiry])
        equity += quantity * (value * closing_fx - leg.mark_price * opening_fx)
        equity -= abs(quantity) * min(0.0003, (leg.bid_price + leg.ask_price) / 16) * opening_fx
        equity -= abs(quantity) * min(0.00015, value / 8) * closing_fx

    groups = quotes.groupby("exchange_time")
    held = 0.0
    prior = data.spot_data.mark_price.at[start]
    for hour in data.spot_data.loc[:expiry].itertuples():
        fx = hour.index_price if usd else 1.0
        equity += held * (1 - prior / hour.mark_price) * fx
        if hour.Index == expiry:
            break
        target = sum(
            quantity * (leg.mark_price - leg.delta) * leg.underlying_price / hour.mark_price
            for leg in groups.get_group(hour.Index).itertuples()
        )
        trade = target - held
        equity += trade * (hour.mark_price / hour.last_price - 1) * fx
        equity -= abs(trade) * 0.0005 * fx
        if hour.Index != start:
            equity -= target * hour.fund * fx
        held = target
        prior = hour.mark_price
    return equity


@pytest.mark.parametrize("usd", [False, True])
def test_shared_hour_and_next_quantity(market: Market, costs: vts.Costs, usd: bool) -> None:
    data, orders = _through(market, 2)
    result = _replay((data, orders), costs, usd=usd)
    first, boundary = orders.entry
    end = orders.expiry.iloc[1]
    spot = data.spot_data.index_price
    initial, shared, final = (spot.at[t] if usd else 1.0 for t in (first, boundary, end))
    equity = _first_equity(data, boundary, usd)
    q1 = -1.0 / initial
    q2 = -equity / shared
    tickets = result.positions
    np.testing.assert_allclose(tickets.quantity, [q1, q1, q2, q2], rtol=0, atol=1e-12)
    assert result.rolls.start_nav.iloc[1] == pytest.approx(equity, abs=1e-12)
    # Both weeks have two uncapped entries and exactly one ITM delivery.
    delivery1 = -abs(q1) * 0.00015 * shared
    entry2 = -abs(q2) * 0.0006 * shared
    delivery2 = -abs(q2) * 0.00015 * final
    fees = result.hourly.option_fee[BOOK]
    assert tickets.loc[tickets.entry == boundary, "fee"].sum() == pytest.approx(entry2, abs=1e-12)
    assert fees.at[boundary] == pytest.approx(delivery1 + entry2, abs=1e-12)
    assert fees.at[end] == pytest.approx(delivery2, abs=1e-12)
    np.testing.assert_allclose(
        result.rolls.option_fee,
        [-0.0006 + delivery1, entry2 + delivery2],
        rtol=0,
        atol=1e-12,
    )


def test_uncapped_netting_and_hedge_independence(market: Market, costs: vts.Costs) -> None:
    data, orders = _through(market, 1)
    orders = orders.assign(again=orders["ATM C"])
    books = {
        "flat": {"ATM C": 1.0, "again": -1.0},
        "long": {"ATM C": 3.0, "again": -1.0},
        "worthless": {"ATM P": -1.0},
    }
    # Exceed the first call's intrinsic to distinguish uncapped delivery.
    uncapped = replace(
        costs,
        premium_cap=None,
        delivery_rate=0.02,
    )
    for liquidate in (False, True):
        result = _replay(
            (data, orders),
            uncapped,
            liquidate=liquidate,
            books=books,
        )
        assert result.positions.series.tolist() == ["long", "worthless"]
        assert result.positions.quantity.tolist() == [2.0, -1.0]
        fees = result.hourly.option_fee
        assert fees["flat"].eq(0).all()
        assert fees["long"].iloc[0] == pytest.approx(-0.0006)
        assert fees["long"].iloc[-1] == pytest.approx(-0.04)
        assert fees["worthless"].iloc[-1] == 0
        np.testing.assert_allclose(
            result.rolls.option_fee,
            [0.0, -0.0406, -0.0003],
            rtol=0,
            atol=1e-12,
        )
    empty = _replay((data, orders), uncapped, books={"flat": books["flat"]})
    assert empty.positions.empty and empty.hourly.option_fee.eq(0).all().all()


def test_unfinished_roll_charges_entry_only(market: Market, costs: vts.Costs) -> None:
    sample = _through(market, 1, short=True)
    result = _replay(sample, costs, liquidate=False)
    assert result.hourly.index[-1] == result.rolls.expiry.iloc[-1] - HOUR
    assert result.hourly.option_fee.iloc[1:].eq(0).all().all()
    assert result.rolls.option_fee.iloc[0] == pytest.approx(-0.0006, abs=1e-12)


def test_reassigned_delivery_fails_with_balanced_nav(market: Market, costs: vts.Costs) -> None:
    result = _replay(_through(market, 2), costs)
    before = result.hourly.copy()
    rolls = result.rolls
    aggregate = rolls.option_fee.sum()
    # Remove the outgoing charge and book it on the next roll. Preserve
    # roll continuity, final equity, all hourly rows and every flow total.
    rolls.loc[0, ["option_fee", "end_nav", "preclose_nav"]] += 0.00015
    rolls.loc[1, "start_nav"] += 0.00015
    rolls.loc[1, "option_fee"] -= 0.00015
    assert rolls.option_fee.sum() == pytest.approx(aggregate, abs=1e-15)
    assert rolls.end_nav.iloc[0] == rolls.start_nav.iloc[1]
    np.testing.assert_allclose(
        rolls.end_nav - rolls.start_nav,
        rolls[list(FLOWS)].sum(axis=1),
        rtol=0,
        atol=1e-12,
    )
    pd.testing.assert_frame_equal(result.hourly, before, check_exact=True)
    with pytest.raises(ArithmeticError, match="roll flows.*option_fee"):
        result.check()


def test_reject_fee_between_entries_and_expiries(market: Market, costs: vts.Costs) -> None:
    result = _replay(_through(market, 1), costs)
    hourly = result.hourly
    # Shift delivery one hour early while preserving hourly and roll NAV identities.
    early, end = hourly.index[-2:]
    hourly.loc[early, ("option_fee", BOOK)] -= 0.00015
    hourly.loc[end, ("option_fee", BOOK)] += 0.00015
    hourly.loc[early, ("nav", BOOK)] -= 0.00015
    hourly.loc[end, ("opening", BOOK)] -= 0.00015
    with pytest.raises(ArithmeticError, match="Unexplained option fee"):
        result.check()
