"""Inverse options on an hourly grid, netting the hedge across contiguous rolls.

Each book holds a fixed number of contracts until index-intrinsic settlement.
Rebalance every hour without a risk band. Use backtest_account_portfolio for
the historical volatility threshold and sparse valuation clock.
"""

from dataclasses import dataclass
from numbers import Real

import numpy as np
import pandas as pd
from option_chain_analytics import OptionsDataDFs

from .execution import Costs
from .funding import Funding, funding_pnl, hourly_rates
from .model_portfolio import ModelPortfolioError, _check_lots, _normalise, _utc, check_quote_times

#: Seven signed changes in account equity, in coin or USD. Positive flows increase NAV and charges reduce it.
FLOWS = ("option", "entry_vs_mark", "option_fee", "perp", "execution", "hedge_fee", "funding")


@dataclass
class Ledger:
    """Reconcile hourly inverse books with their roll totals.

    Attributes:
        hourly: Per-book opening equity, signed flows and closing NAV in account currency.
            Opening equity starts at one. During a roll, ``hedge`` is the hourly target in coin
            and ``units`` is the roll’s opening equity in coin. Both read zero at terminal
            expiry even without hedge liquidation. Shared hours combine old settlement with new
            entry.
        rolls: Entry and expiry, NAV and signed flows per book in coin or USD. Preclose NAV
            precedes final hedge liquidation. Turnover is absolute hedge turnover in coin
            divided by opening NAV in the chosen currency. Gap counts are in hours.
        positions: Nonzero net entry tickets. Quantity is signed underlying units, fill is coin
            per unit and opening NAV and signed entry fee are in account currency. Delivery is
            booked at expiry outside these tickets.
    """
    hourly: pd.DataFrame
    rolls: pd.DataFrame
    positions: pd.DataFrame

    def _check_option_fees(self) -> None:
        """Split shared hours into entry tickets and the expiring roll's delivery.

        All charges here are signed account amounts. At time t, delivery is
        hourly option fees less the sum of entry fees posted to that book at t.
        """
        hourly = self.hourly.option_fee
        entries = np.zeros(hourly.shape)
        tickets = self.positions
        if not tickets.empty:
            times = hourly.index.get_indexer(tickets.entry)
            books = hourly.columns.get_indexer(tickets.series)
            if (times < 0).any() or (books < 0).any():
                raise ArithmeticError("Invalid option fee ticket time or series")
            fees = tickets.fee.to_numpy(float)
            if not np.isfinite(fees).all() or (fees > 0).any():
                raise ArithmeticError("Invalid entry option fee")
            np.add.at(entries, (times, books), fees)

        for name, rows in self.rolls.groupby("series", sort=False):
            entry = entries[:, hourly.columns.get_loc(name)]
            residual = hourly[name].to_numpy() - entry
            if np.any(entry[~hourly.index.isin(rows.entry)]):
                raise ArithmeticError(f"Unexpected entry option fee for {name}")
            other = residual[~hourly.index.isin(rows.expiry)]
            if (residual > 1e-10).any() or (np.abs(other) > 1e-10).any():
                raise ArithmeticError(f"Unexplained option fee for {name}")
            delivery = pd.Series(residual, index=hourly.index).reindex(rows.expiry, fill_value=0.0)
            totals = entry[hourly.index.get_indexer(rows.entry)] + delivery.to_numpy()
            if not np.allclose(
                totals,
                rows.option_fee,
                rtol=1e-10,
                atol=1e-10,
            ):
                raise ArithmeticError(f"Invalid roll flows for {name}, option_fee")

    def check(self) -> None:
        """Return ``None`` after checking hourly and roll balances, continuity and fee
        allocation in account currency. Raise ``ArithmeticError`` on a failed reconciliation.
        """
        x = self.hourly
        error = x.nav - x.opening - sum(x[k] for k in FLOWS)
        r = self.rolls
        gap = r.end_nav - r.start_nav - r[list(FLOWS)].sum(axis=1)
        if (
            not np.isfinite(error).all().all()
            or not np.isfinite(gap).all()
            or (x.nav <= 0).any().any()
            or error.abs().max().max() > 1e-10
            or gap.abs().max() > 1e-10
        ):
            raise ArithmeticError(
                f"Invalid book, hourly residual {error.abs().max().max()}, roll residual {gap.abs().max()}"
            )
        # Neither a compensating change to opening and closing equity nor
        # an offset between flow categories should pass the roll checks.
        groups = r.groupby("series", sort=False)
        for label, actual, expected in (
            ("hourly continuity", x.opening, x.nav.shift(fill_value=1.0)),
            ("roll continuity", r.start_nav, groups.end_nav.shift(fill_value=1.0)),
            ("ending NAV", groups.end_nav.last().reindex(x.nav.columns), x.nav.iloc[-1]),
        ):
            if not np.allclose(actual, expected, rtol=1e-10, atol=1e-10):
                raise ArithmeticError(f"Invalid {label}")
        # The boundary hour belongs to the old book for settlement and
        # accruals, and the new book for entry fills and net hedge turnover.
        for name, rows in groups:
            starts = x.index.get_indexer(rows.entry)
            if (starts < 0).any() or (np.diff(starts) <= 0).any() or starts[-1] >= len(x) - 1:
                raise ArithmeticError("Invalid roll clock")
            for key in FLOWS:
                if key == "option_fee":
                    continue
                offset = int(key in ("option", "perp", "funding"))
                flows = x[key][name].to_numpy()
                totals = np.add.reduceat(flows, starts + offset)
                if np.any(flows[: starts[0] + offset]) or not np.allclose(
                    totals, rows[key], rtol=1e-10, atol=1e-10
                ):
                    raise ArithmeticError(f"Invalid roll flows for {name}, {key}")
        self._check_option_fees()


def _entry_expiries(chain: pd.DataFrame, adds: pd.DataFrame) -> pd.Series:
    """Resolve each lot's UTC expiry from its exact opening quote."""
    if not isinstance(chain["exchange_time"].dtype, pd.DatetimeTZDtype):
        raise TypeError("Option exchange_time must be timezone-aware")
    quotes = chain.loc[chain.exchange_time.isin(adds.timestamp)].set_index(
        ["exchange_time", "contract"], drop=False
    )
    keys = pd.MultiIndex.from_frame(adds[["timestamp", "contract"]])
    quotes = quotes.loc[quotes.index.isin(keys)]
    for problem, mask in (
        ("Missing", ~keys.isin(quotes.index)),
        ("Duplicate", keys.isin(quotes.index[quotes.index.duplicated()])),
    ):
        if mask.any():
            bad = adds.loc[mask]
            raise ModelPortfolioError(
                f"{problem} entry quote for {bad.contract.iloc[0]} at {bad.timestamp.iloc[0]}",
                bad,
            )
    quotes = quotes.reindex(keys)
    check_quote_times(quotes, inverse_source=True)
    return pd.Series([_utc(t, "expiry") for t in quotes["expiry"]], index=adds.index)


def inverse_orders(
    data: OptionsDataDFs, model_portfolio: pd.DataFrame
) -> tuple[pd.DataFrame, dict[str, float]]:
    """Convert whole-lot model instructions to fixed-weight inverse rolls.

    Args:
        data: OCA chain with one observation per opening time and contract.
            Expiry is read at entry. Settlement needs no expired option quote.
        model_portfolio: Five-column model log with optional package metadata.
            Holds are ignored. Each signed allocation is a relative exposure
            per unit of opening equity, fixed by leg across rolls.

    Returns:
        UTC entry and expiry times with contract columns in first-roll order,
        and a mapping of leg names to weights. Without package metadata, legs
        are named leg1 through legN in declared order. The ledger nets weights
        by contract and computes quantities from opening equity.

    Raises:
        ModelPortfolioError: Invalid instructions, ambiguous opening quotes or
            incomplete settlement. Only the last roll may omit all closes.
            Backtest an unfinished final roll with liquidate=False.
    """
    if not isinstance(model_portfolio, pd.DataFrame):
        raise ModelPortfolioError("model_portfolio must be a DataFrame", pd.DataFrame())
    try:
        log = _normalise(model_portfolio, clock=None)
        if log.empty:
            raise ValueError("No inverse orders after ignoring holds")
        _check_lots(log)
        adds = log.loc[log.log_type_model == "add"].copy()
        adds["expiry"] = _entry_expiries(data.chain_ts, adds)
    except ModelPortfolioError:
        raise
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ModelPortfolioError(str(exc), model_portfolio) from exc

    closes = log.loc[log.log_type_model == "close"]
    orders = []
    legs: dict[str, float] = {}
    last = adds.timestamp.iloc[-1]
    for entry, batch in adds.groupby("timestamp", sort=False):
        for field in ("package_id", "roll_id"):
            if field in batch and batch[field].nunique() != 1:
                raise ModelPortfolioError(f"Multiple {field} values at {entry}", batch)
        expiry = batch.expiry.iloc[0]
        if expiry <= entry or not batch.expiry.eq(expiry).all():
            raise ModelPortfolioError(f"Require one common later expiry at {entry}", batch)

        names = (
            batch.leg_id.astype(str).tolist()
            if "leg_id" in batch
            else [f"leg{i + 1}" for i in range(len(batch))]
        )
        if len(set(names)) != len(names) or {"entry", "expiry"}.intersection(names):
            raise ModelPortfolioError(f"Duplicate or reserved leg names {names}", batch)
        weights = dict(zip(names, batch.allocated_size.astype(float)))
        if not orders:
            legs = weights
        elif weights != legs:
            raise ModelPortfolioError(f"Changed legs or weights at {entry}: {weights}", batch)

        closing = closes.loc[closes.trade_id.isin(batch.trade_id)]
        if not closing.empty or entry != last:
            if len(closing) != len(batch):
                missing = batch.loc[~batch.trade_id.isin(closing.trade_id)]
                raise ModelPortfolioError(f"Missing whole-lot close at {expiry}", missing)
            wrong = closing.loc[closing.timestamp != expiry]
            if not wrong.empty:
                raise ModelPortfolioError(f"Close must coincide with expiry {expiry}", wrong)
        orders.append({"entry": entry, "expiry": expiry, **dict(zip(names, batch.contract))})

    return pd.DataFrame(orders, columns=["entry", "expiry", *legs]), legs


def backtest_inverse(
    data: OptionsDataDFs,
    orders: pd.DataFrame,
    books: dict[str, dict[str, float]],
    costs: Costs,
    funding: Funding,
    *,
    usd: bool,
    liquidate: bool,
) -> Ledger:
    """Replay contiguous inverse rolls with hourly hedge rebalancing and index settlement.

    Hold the net option quantity fixed within each roll. At expiry, divide positive intrinsic
    value by the index for the coin payoff. Hedge trades at a shared boundary use only the
    change from the carried position.

    Args:
        data: Hourly OCA market with index, perpetual mark and last trade in USD per coin, plus
            one realised decimal funding rate per hour. Active options require coin marks,
            signed deltas, dated forwards and source times no later than observation. Supply
            ``funding_proxy`` on the market and ``estimated`` on options. Entry reads both bid
            and ask columns even for mark fills. Settlement uses the strike and option right.
        orders: Time-zone-aware entry and expiry times and one contract column per referenced
            leg. Each expiry meets the next entry. The final roll must cover the last hour.
        books: Map each book name to signed leg weights per unit of opening coin equity. Net by
            contract, then multiply by pre-trade NAV in coin. Positive quantities are long.
        costs: Option pricing and fee rules. Hedge trades execute at the last price and revalue
            at the perpetual mark. Delivery fees on positive intrinsic settle before sizing the
            replacement.
        funding: Use ``Funding.PRIOR`` or ``Funding.TARGET`` for ending-hour accruals. At a
            roll boundary, funding belongs to the expiring book.
        usd: Report equity and flows in USD when true and coin otherwise. Divide opening USD
            NAV by the entry index to size the roll. Convert each charge at its own index.
        liquidate: True closes the carried hedge at the last hour and requires expiry then.
            False skips liquidation and permits an unfinished roll that still rebalances
            through the last hour. Options settle if expiry is observed.

    Returns:
        A checked ledger of hourly books, roll totals and signed entry tickets.

    Raises:
        TypeError: A currency or liquidation flag is not boolean, or costs have the wrong type.
        ValueError: Weights, timing, market observations, quotes or funding are invalid.
        ArithmeticError: Equity or the hourly and roll reconciliations fail.
    """
    if (
        not isinstance(orders, pd.DataFrame)
        or not orders.columns.is_unique
        or not {"entry", "expiry"}.issubset(orders)
    ):
        raise ValueError("Inverse replay requires dated entry/expiry orders, not a model event log")
    if orders.empty or not isinstance(books, dict) or not books:
        raise ValueError("Supply dated orders and signed books")
    for name, legs in books.items():
        if not isinstance(legs, dict) or not legs:
            raise ValueError(f"Empty or invalid book {name}")
        for leg, weight in legs.items():
            if leg not in orders or not all(isinstance(c, str) and c.strip() for c in orders[leg]):
                raise ValueError(f"Missing option identifiers for {leg}")
            if (
                isinstance(weight, bool)
                or not isinstance(weight, Real)
                or not np.isfinite(weight)
                or weight == 0
            ):
                raise ValueError(f"Invalid signed weight for {leg}")
    if not isinstance(usd, bool) or not isinstance(liquidate, bool):
        raise TypeError("usd and liquidate must be booleans")
    if not isinstance(costs, Costs):
        raise TypeError("Specify inverse option and hedge Costs")
    if funding not in (Funding.PRIOR, Funding.TARGET):
        raise ValueError("Choose prior or end-target hourly funding")
    market = data.spot_data
    clock = market.index
    rates = hourly_rates(market.fund, clock)
    prices = market[["index_price", "mark_price", "last_price"]].to_numpy(float)
    if not (np.isfinite(prices) & (prices > 0)).all():
        raise ValueError("Missing or nonpositive price")
    spot, perp, last = prices.T
    fx = spot if usd else np.ones_like(spot)
    panel = data.chain_ts.set_index(["exchange_time", "contract"])
    if not panel.index.is_unique:
        raise ValueError("Repeated contract and observation time")
    orders = orders.copy()
    for field in ("entry", "expiry"):
        times = pd.DatetimeIndex(orders[field])
        orders[field] = times
        if times.tz is None or times.hasnans or not times[times <= clock[-1]].isin(clock).all():
            raise ValueError(f"Invalid or off-clock inverse {field}")
        if field == "entry" and times.max() >= clock[-1]:
            raise ValueError("Each inverse entry needs a subsequent valuation")
    if liquidate and orders.expiry.iloc[-1] > clock[-1]:
        raise ValueError("A partial terminal roll must remain open")
    n = len(books)
    names = list(books)
    cash = {k: np.zeros((len(clock), n)) for k in FLOWS}
    hedge = np.zeros_like(cash["perp"])
    size = np.zeros_like(hedge)
    history = []
    positions = []
    nav = np.ones(n)
    carried = np.zeros(n)
    prior = None
    for order in orders.to_dict("records"):
        a = clock.get_loc(order["entry"])
        maturity = order["expiry"]
        b = clock.get_loc(min(clock[-1], maturity))
        expires = clock[b] == maturity
        if b <= a or (prior is not None and prior != a):
            raise ValueError("Rolls must be contiguous and increasing")
        prior = b
        stop = b + 1 - int(expires)
        close = expires and liquidate and b == len(clock) - 1
        # Merge legs selecting the same option before crossing a spread or charging fees.
        ids = list(dict.fromkeys(order[leg] for strategy in books.values() for leg in strategy))
        weights = np.zeros((len(ids), n))
        for j, legs in enumerate(books.values()):
            for leg, count in legs.items():
                weights[ids.index(order[leg]), j] += count
        active = clock[a:stop]
        index = pd.MultiIndex.from_product([active, ids], names=panel.index.names)
        obs = panel.reindex(index)
        if (
            obs.source_time.isna().any()
            or (pd.DatetimeIndex(obs.source_time) > index.get_level_values(0)).any()
            or not obs.expiry.eq(maturity).all()
        ):
            raise ValueError(f"Invalid observation for {ids} at {clock[a]}")

        shape = (len(active), len(ids))
        marks, delta, forward = (
            obs[key].to_numpy(float).reshape(shape)
            for key in ("mark_price", "delta", "underlying_price")
        )
        if (
            not np.isfinite(marks + delta + forward).all()
            or (marks < 0).any()
            or (forward <= 0).any()
        ):
            raise ValueError("Invalid marks, deltas or dated forwards")
        entry = obs.iloc[: len(ids)]
        units = nav / fx[a]
        qty = weights * units
        fill, fee = costs.option(
            qty,
            marks[0, :, None],
            entry.bid_price.to_numpy(float)[:, None],
            entry.ask_price.to_numpy(float)[:, None],
        )
        fill = np.broadcast_to(fill, qty.shape)
        for i, j in zip(*np.nonzero(qty)):
            positions.append(
                {
                    "entry": clock[a],
                    "expiry": maturity,
                    "series": names[j],
                    "contract": ids[i],
                    "source_time": entry.source_time.iat[i],
                    "opening": nav[j],
                    "quantity": qty[i, j],
                    "fill": fill[i, j],
                    "fee": fee[i, j] * fx[a],
                }
            )
        # Isolate old settlement and new entry even when they share a timestamp.
        flow = {k: np.zeros((b - a + 1, n)) for k in FLOWS}
        flow["option_fee"][0] = fee.sum(axis=0) * fx[a]
        flow["entry_vs_mark"][0] = ((marks[0, :, None] - fill) * qty).sum(axis=0) * fx[a]
        target = ((marks - delta) * forward @ weights) * (units / perp[a:stop, None])
        trade = np.diff(target, axis=0, prepend=carried[None, :])
        hedge[a:stop] = target
        size[a:stop] = units
        turnover = np.abs(trade).sum(axis=0)
        improvement, charge = costs.perpetual(trade, perp[a:stop, None], last[a:stop, None])
        flow["execution"][: len(active)] = improvement * fx[a:stop, None]
        flow["hedge_fee"][: len(active)] = charge * fx[a:stop, None]
        if expires:
            sign = np.where(entry.optiontype == "C", 1, -1)
            payoff = np.maximum(sign * (spot[b] - entry.strike.to_numpy(float)), 0) / spot[b]
            if costs.delivery_rate:
                delivery = costs._delivery_fee(qty, payoff[:, None])
                flow["option_fee"][-1] = delivery.sum(axis=0) * fx[b]
            marks = np.vstack((marks, payoff))
        value = (marks * fx[a : b + 1, None]) @ weights
        flow["option"][1:] = np.diff(value, axis=0) * units
        held = target[: b - a]
        flow["perp"][1:] = (
            held * (np.diff(perp[a : b + 1]) / perp[a + 1 : b + 1] * fx[a + 1 : b + 1])[:, None]
        )
        ending = np.zeros_like(held)
        ending[: len(target) - 1] = target[1:]
        flow["funding"][1:] = funding_pnl(
            (rates[a + 1 : b + 1] * fx[a + 1 : b + 1])[:, None], held, ending, funding
        )
        carried = target[-1]
        preclose = nav + sum(v.sum(axis=0) for v in flow.values())
        if close:
            turnover += abs(carried)
            extra, cost = costs.perpetual(-carried, perp[b], last[b])
            flow["execution"][-1] += extra * fx[b]
            flow["hedge_fee"][-1] += cost * fx[b]
        totals = {k: v.sum(axis=0) for k, v in flow.items()}
        end = nav + sum(totals.values())
        gaps = obs["estimated"].to_numpy(bool).reshape(shape)
        missing = (gaps.astype(int) @ (weights != 0)).astype(bool).sum(axis=0)
        proxies = market.funding_proxy.iloc[a + 1 : b + 1].sum()
        history.append(
            pd.DataFrame(
                dict(
                    entry=clock[a],
                    expiry=maturity,
                    series=names,
                    start_nav=nav,
                    end_nav=end,
                    preclose_nav=preclose,
                    turnover=turnover / nav,
                    missing_option_hours=missing,
                    proxy_funding_hours=proxies,
                    **totals,
                )
            )
        )
        for k, v in flow.items():
            cash[k][a : b + 1] += v
        nav = end
    if prior != len(clock) - 1 or (liquidate and not close):
        raise ValueError("Last roll does not cover the study endpoint")
    equity = 1 + np.cumsum(sum(cash.values()), axis=0)
    fields = dict(
        opening=np.vstack([np.ones(n), equity[:-1]]), **cash, nav=equity, hedge=hedge, units=size
    )
    hourly = pd.concat(
        {k: pd.DataFrame(x, index=clock, columns=list(books)) for k, x in fields.items()}, axis=1
    )
    result = Ledger(hourly, pd.concat(history, ignore_index=True), pd.DataFrame(positions))
    result.check()
    return result
