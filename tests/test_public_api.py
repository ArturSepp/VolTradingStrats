"""Check all presets against explicit generic legs and independent signed cash flows."""

import inspect
import re
from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from option_chain_analytics import OptionsDataDFs, generate_simulated_options_data

import vol_trading_strats as ss
from tests.test_multi_leg import DAY, SEED, chain
from vol_trading_strats.backtest.account_report_data import AccountSpecs, PortfolioSizing
from vol_trading_strats.backtest.backtest_account_portfolio import backtest_account_portfolio
from vol_trading_strats.backtest.long_calls import LongCallResults, long_calls
from vol_trading_strats.backtest.settlement import OptionSettlementPolicy
from vol_trading_strats.backtest.strategies_config import GenericOptionStrategy

D10 = {"min": 0.05, "target": 0.10, "max": 0.15}
D25 = {"min": 0.20, "target": 0.25, "max": 0.30}
D30 = {"min": 0.20, "target": 0.30, "max": 0.40}
D50 = {"min": 0.40, "target": 0.50, "max": 0.60}


@dataclass(frozen=True)
class Case:
    name: str
    kwargs: dict
    legs: list[ss.Leg]
    # Expected tickers and quantities are literal test inputs, independent of Leg.
    tickers: tuple[str, ...]
    sizes: tuple[int, ...]
    mark_pnl: float
    order: str = "ascending"


# The hand-priced chain repeats the same native premiums for each expiry.
# Every expected P&L is per package before account scaling and fees.
CASES = [
    Case("long_calls", {}, [ss.Leg("C", 1, delta=D30)], ("C105",), (1,), 2),
    Case("short_calls", {}, [ss.Leg("C", -1, delta=D30)], ("C105",), (-1,), -2),
    Case("long_puts", {}, [ss.Leg("P", 1, delta=D30)], ("P95",), (1,), -1),
    Case("short_puts", {}, [ss.Leg("P", -1, delta=D30)], ("P95",), (-1,), 1),
    Case(
        "long_straddles",
        {},
        [ss.Leg("P", 1, atm=True), ss.Leg("C", 1, atm=True)],
        ("P100", "C100"),
        (1, 1),
        -1,
    ),
    Case(
        "short_straddles",
        {},
        [ss.Leg("P", -1, atm=True), ss.Leg("C", -1, atm=True)],
        ("P100", "C100"),
        (-1, -1),
        1,
    ),
    Case(
        "long_strangles",
        {},
        [ss.Leg("P", 1, delta=D25), ss.Leg("C", 1, delta=D25)],
        ("P95", "C105"),
        (1, 1),
        1,
    ),
    Case(
        "short_strangles",
        {},
        [ss.Leg("P", -1, delta=D25), ss.Leg("C", -1, delta=D25)],
        ("P95", "C105"),
        (-1, -1),
        -1,
    ),
    Case(
        "call_spreads",
        {},
        [ss.Leg("C", 1, delta=D50), ss.Leg("C", -1, delta=D25)],
        ("C100", "C105"),
        (1, -1),
        0,
    ),
    Case(
        "put_spreads",
        {},
        [ss.Leg("P", 1, delta=D50), ss.Leg("P", -1, delta=D25)],
        ("P100", "P95"),
        (1, -1),
        -2,
        "descending",
    ),
    Case(
        "risk_reversals",
        {},
        [ss.Leg("C", 1, delta=D25), ss.Leg("P", -1, delta=D25)],
        ("C105", "P95"),
        (1, -1),
        3,
    ),
    Case(
        "butterflies",
        {"body_strike": 100, "width": 5},
        [ss.Leg("C", 1, strike=95), ss.Leg("C", -2, strike=100), ss.Leg("C", 1, strike=105)],
        ("C95", "C100", "C105"),
        (1, -2, 1),
        -1,
    ),
    Case(
        "iron_condors",
        {},
        [
            ss.Leg("P", 1, delta=D10),
            ss.Leg("P", -1, delta=D25),
            ss.Leg("C", -1, delta=D25),
            ss.Leg("C", 1, delta=D10),
        ],
        ("P90", "P95", "C105", "C110"),
        (1, -1, -1, 1),
        -1.25,
    ),
]

VARIANTS = [
    Case("long_calls", {"leg1_strike": 100}, [ss.Leg("C", 1, strike=100)], ("C100",), (1,), 2),
    Case(
        "short_calls", {"leg1_strike": 110}, [ss.Leg("C", -1, strike=110)], ("C110",), (-1,), -0.5
    ),
    Case("long_puts", {"leg1_strike": 100}, [ss.Leg("P", 1, strike=100)], ("P100",), (1,), -3),
    Case("short_puts", {"leg1_strike": 90}, [ss.Leg("P", -1, strike=90)], ("P90",), (-1,), 0.75),
    Case(
        "long_straddles",
        {"strike": 105},
        [ss.Leg("P", 1, strike=105), ss.Leg("C", 1, anchor=1)],
        ("P105", "C105"),
        (1, 1),
        0,
    ),
    Case(
        "short_straddles",
        {"strike": 95},
        [ss.Leg("P", -1, strike=95), ss.Leg("C", -1, anchor=1)],
        ("P95", "C95"),
        (-1, -1),
        0,
    ),
    Case(
        "long_strangles",
        {"leg1_delta": D25, "leg2_delta": D10},
        [ss.Leg("P", 1, delta=D25), ss.Leg("C", 1, delta=D10)],
        ("P95", "C110"),
        (1, 1),
        -0.5,
    ),
    Case(
        "short_strangles",
        {"leg1_delta": D10, "leg2_delta": D25},
        [ss.Leg("P", -1, delta=D10), ss.Leg("C", -1, delta=D25)],
        ("P90", "C105"),
        (-1, -1),
        -1.25,
    ),
    Case(
        "call_spreads",
        {"ratios": (1, -2), "leg1_delta": D25, "leg2_delta": D10},
        [ss.Leg("C", 1, delta=D25), ss.Leg("C", -2, delta=D10)],
        ("C105", "C110"),
        (1, -2),
        1,
    ),
    Case(
        "call_spreads",
        {"ratios": (-1, 2)},
        [ss.Leg("C", -1, delta=D50), ss.Leg("C", 2, delta=D25)],
        ("C100", "C105"),
        (-1, 2),
        2,
    ),
    Case(
        "put_spreads",
        {"ratios": (1, -2), "leg1_strike": 95, "width": 5},
        [ss.Leg("P", 1, strike=95), ss.Leg("P", -2, anchor=1, offset=-5)],
        ("P95", "P90"),
        (1, -2),
        0.5,
        "descending",
    ),
    Case(
        "call_spreads",
        {"direction": "short", "leg1_strike": 105, "width": 5},
        [ss.Leg("C", -1, strike=105), ss.Leg("C", 1, anchor=1, offset=5)],
        ("C105", "C110"),
        (-1, 1),
        -1.5,
    ),
    Case(
        "put_spreads",
        {"direction": "short", "leg2_delta": D10},
        [ss.Leg("P", -1, delta=D50), ss.Leg("P", 1, delta=D10)],
        ("P100", "P90"),
        (-1, 1),
        2.25,
        "descending",
    ),
    Case(
        "risk_reversals",
        {"direction": "short", "leg1_delta": D25, "leg2_delta": D25},
        [ss.Leg("C", -1, delta=D25), ss.Leg("P", 1, delta=D25)],
        ("C105", "P95"),
        (-1, 1),
        -3,
    ),
    Case(
        "risk_reversals",
        {"ratios": (2, -1), "leg1_delta": D10, "leg2_delta": D25},
        [ss.Leg("C", 2, delta=D10), ss.Leg("P", -1, delta=D25)],
        ("C110", "P95"),
        (2, -1),
        2,
    ),
    Case(
        "butterflies",
        {"body_strike": 100, "width": 5, "right": "P", "direction": "short"},
        [ss.Leg("P", -1, strike=95), ss.Leg("P", 2, strike=100), ss.Leg("P", -1, strike=105)],
        ("P95", "P100", "P105"),
        (-1, 2, -1),
        -3,
    ),
    Case(
        "iron_condors",
        {
            "put_strike": 95,
            "call_strike": 105,
            "put_width": 5,
            "call_width": 5,
            "direction": "long",
        },
        [
            ss.Leg("P", -1, strike=90),
            ss.Leg("P", 1, strike=95),
            ss.Leg("C", 1, strike=105),
            ss.Leg("C", -1, strike=110),
        ],
        ("P90", "P95", "C105", "C110"),
        (-1, 1, 1, -1),
        1.25,
    ),
]


def compare_views(case, data, **rules):
    result = getattr(ss, case.name)(data, **case.kwargs, **rules)
    generic = ss.multi_leg(data, legs=case.legs, strike_order=case.order, **rules)
    assert isinstance(result, ss.StrategyResults)
    assert result.contracts == generic.contracts
    for field in ("summary", "opportunities", "portfolio_options", "model_portfolio", "rejections"):
        pd.testing.assert_frame_equal(
            getattr(result, field), getattr(generic, field), check_exact=True
        )
    return result, generic


def test_preset_inventory_and_compatibility_imports():
    assert "inverse_orders" in ss.__all__
    assert callable(ss.inverse_orders)
    from vol_trading_strats.backtest.inverse import Ledger

    assert len(ss.__all__) == 36
    assert {"FLOWS", "Ledger"} <= set(ss.__all__)
    assert ss.FLOWS == (
        "option", "entry_vs_mark", "option_fee", "perp", "execution", "hedge_fee", "funding",
    )
    assert ss.Ledger is Ledger
    assert ss.long_calls is long_calls
    assert ss.StrategyResults is LongCallResults is ss.LongCallResults
    from vol_trading_strats.backtest import presets

    assert {c.name for c in CASES} == {
        name
        for name in ss.__all__
        if getattr(getattr(presets, name, None), "__module__", None) == presets.__name__
    }


@pytest.mark.parametrize("case", CASES + VARIANTS, ids=lambda c: c.name)
def test_two_rolls_exact_views_tickers_quantities_and_signed_mark_pnl(case):
    frame = chain(expiries=(50, 61, 91), days=(0, 1, 2, 20, 31, 32, 61))
    result, _ = compare_views(
        case,
        SimpleNamespace(chain_ts=frame),
        max_entry_dte=60,
        exit_dte=30,
        dte_interval=5,
        min_bid_ask=0.10,
        min_spread=0.25,
        max_spread=0.25,
        capital=20,
        quote_unit="USD/share",
        policy=lambda t, choices: (choices.package_id.iloc[0], 1.5),
    )
    contracts = [[f"{ticker}-{expiry}" for ticker in case.tickers] for expiry in (61, 91)]
    assert result.contracts == contracts[0] + contracts[1]
    assert result.portfolio_options.ratio.tolist() == list(case.sizes) * 2
    assert result.portfolio_options.mark_pnl.eq(case.mark_pnl).all()
    assert result.opportunities.mark_return.eq(case.mark_pnl / 20).all()
    assert result.opportunities.quote_unit.eq("USD/share").all()
    assert result.summary.index.categories[0].length == 5
    events = result.model_portfolio
    assert events.contract.tolist() == contracts[0] * 2 + contracts[1] * 2
    assert events.allocated_size.tolist() == [1.5 * x for x in case.sizes] * 4
    assert events.trade_id.nunique() == 2 * len(case.sizes)
    assert (
        events.log_type_model.tolist()
        == (["add"] * len(case.sizes) + ["close"] * len(case.sizes)) * 2
    )
    assert events.timestamp.tolist() == [
        SEED + n * DAY for n in (1, 31, 31, 61) for _ in case.sizes
    ]


@pytest.fixture(scope="module")
def oca_data():
    return make_oca_data()


def make_oca_data():
    # Use native OCA quotes, pricing and instrument metadata. Set only the delta
    # grid and forward reference so the expected strike IDs are unambiguous.
    times = pd.date_range(SEED, periods=3, freq="D")
    data = generate_simulated_options_data(
        ticker="DEMO",
        value_times=times,
        expiries=[SEED + 32 * DAY],
        spot_prices=[100.0] * len(times),
        strike_multipliers=[0.90, 0.95, 1.0, 1.05, 1.10],
    )
    x = data.chain_ts.copy()
    levels = x.strike.round(6).map({90: 0.90, 95: 0.75, 100: 0.50, 105: 0.25, 110: 0.10})
    assert levels.notna().all()
    x["delta"] = levels - x.optiontype.eq("P").astype(float)
    x["forward_price"] = 100.0
    return OptionsDataDFs(chain_ts=x, spot_data=data.spot_data, ticker="DEMO")


def account(data, log):
    return backtest_account_portfolio(
        data,
        log,
        AccountSpecs(
            initial_deposit_usd=100_000.0,
            trade_level_usd=10_000.0,
            portfolio_sizing=PortfolioSizing.USD_CONSTANT_TRADE_LEVEL,
            traded_premium_charge=0.0,
            is_trade_at_bid_ask=False,
        ),
        GenericOptionStrategy(),
        data.get_start_end_date(),
        account_portfolio_event_freq="B",
        hour_offset=23,
        settlement_policy=OptionSettlementPolicy.US_INDEX_OPTION_MARK,
        record_account_portfolio_history_log=True,
    )


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_native_oca_exact_fills_and_usd_nav(case, oca_data):
    preset, generic = compare_views(case, oca_data)
    assert preset.contracts == [f"DEMO-20240202-{s[0]}-{s[1:]}" for s in case.tickers]
    # OCA builds K as spot times the multiplier. 100 * 1.10 is one ULP
    # above 110. The ticker and all preset-vs-generic values must match exactly.
    np.testing.assert_array_max_ulp(
        preset.portfolio_options.strike.to_numpy(), [float(s[1:]) for s in case.tickers], maxulp=1
    )
    assert preset.portfolio_options.right.tolist() == [s[0] for s in case.tickers]
    a = account(oca_data, preset.model_portfolio)
    b = account(oca_data, generic.model_portfolio)
    assert a.last_portfolio.empty and len(a.pnl_usd) == 3
    pd.testing.assert_frame_equal(a.model_event_log, b.model_event_log, check_exact=True)
    pd.testing.assert_frame_equal(a.pnl_usd, b.pnl_usd, check_exact=True)
    fills = a.get_account_portfolio_history_log()
    expected = b.get_account_portfolio_history_log()
    pd.testing.assert_frame_equal(fills, expected, check_exact=True)
    assert a.model_event_log.num_contracts.tolist() == list(case.sizes) * 2
    assert np.isfinite(a.pnl_usd.portfolio_nav).all()
    # A 10,000 USD trade at 100 USD spot is 100 underlying units per leg ratio.
    expected_pnl = 100 * preset.portfolio_options.mark_pnl.iloc[0]
    assert a.pnl_usd.portfolio_nav.iloc[-1] - 100_000 == pytest.approx(expected_pnl, abs=1e-9)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_incomplete_presets_have_no_fills_and_keep_rejection_reasons(case):
    frame = chain()
    frame.loc[frame.optiontype == case.tickers[0][0], "bid_price"] = 0
    result, _ = compare_views(case, SimpleNamespace(chain_ts=frame))
    assert result.model_portfolio.empty and result.contracts == []
    assert result.rejections.reason.tolist() == ["no_eligible_quote_leg_1"]


def test_different_condor_widths_and_delta_overrides():
    frame = chain()
    extra = frame.loc[frame.contract == "C110-61"].assign(
        contract="C115-61", strike=115, delta=0.03
    )
    data = SimpleNamespace(chain_ts=pd.concat([frame, extra], ignore_index=True))
    wide = ss.iron_condors(data, put_strike=95, call_strike=105, put_width=5, call_width=10)
    assert wide.contracts == ["P90-61", "P95-61", "C105-61", "C115-61"]
    band = {"min": 0.01, "target": 0.03, "max": 0.04}
    selected = ss.iron_condors(
        data, leg1_delta=D10, leg2_delta=D25, leg3_delta=D25, leg4_delta=band
    )
    assert selected.contracts == wide.contracts
    pd.testing.assert_frame_equal(selected.model_portfolio, wide.model_portfolio, check_exact=True)


@pytest.mark.parametrize(
    "name, kwargs",
    [
        ("long_calls", {"leg1_delta": D30, "leg1_strike": 105}),
        ("short_puts", {"leg1_strike": 0}),
        ("long_strangles", {"leg2_delta": {}}),
        ("call_spreads", {"width": 5, "leg2_delta": D10}),
        ("put_spreads", {"width": -5}),
        ("call_spreads", {"direction": "short", "ratios": (1, -2)}),
        ("put_spreads", {"ratios": (1, 1)}),
        ("risk_reversals", {"ratios": (0, -1)}),
        ("risk_reversals", {"ratios": (1, np.nan)}),
        ("risk_reversals", {"ratios": (1,)}),
        ("risk_reversals", {"direction": "unknown"}),
        ("butterflies", {"body_strike": 100, "width": 0}),
        ("butterflies", {"body_strike": 100, "width": 100}),
        ("butterflies", {"body_strike": 100, "width": 5, "right": "X"}),
        ("iron_condors", {"put_strike": 95, "call_width": 5}),
        (
            "iron_condors",
            {
                "put_strike": 95,
                "call_strike": 105,
                "put_width": 5,
                "call_width": 5,
                "leg3_delta": D25,
            },
        ),
        ("iron_condors", {"put_strike": 105, "call_strike": 95, "put_width": 5, "call_width": 5}),
        ("iron_condors", {"put_strike": 95, "call_strike": 105, "put_width": 0, "call_width": 5}),
    ],
)
def test_reject_ambiguous_or_invalid_definitions(name, kwargs):
    with pytest.raises(ValueError):
        getattr(ss, name)(SimpleNamespace(chain_ts=chain()), **kwargs)


def test_exports_are_documented() -> None:
    """Match the reference and Google-style entries to the live public API."""
    root = Path(__file__).resolve().parents[1]
    page = (root / "docs/api.rst").read_text(encoding="utf-8")
    directives = re.findall(
        r"^\.\. auto(function|class|data):: vol_trading_strats\.(\w+)[ \t]*$", page, re.MULTILINE
    )
    gaps = []

    def section(doc: str, heading: str) -> list[str]:
        lines = doc.splitlines()
        if heading not in lines:
            return []
        body = []
        for line in lines[lines.index(heading) + 1:]:
            if line and not line.startswith(" "):
                break
            if line.strip():
                body.append(line)
        return body

    def entries(doc: str, heading: str) -> list[str]:
        body = section(doc, heading)
        names = []
        if body:
            indent = len(body[0]) - len(body[0].lstrip())
            for line in body:
                if len(line) - len(line.lstrip()) == indent:
                    match = re.match(r"(?:\*\*)?(\w+)(?: \(.+\))?:", line.lstrip())
                    if match:
                        names.append(match.group(1))
        return sorted(names)

    for name in ss.__all__:
        obj = getattr(ss, name)
        doc = inspect.cleandoc(obj.__doc__ or "")
        if inspect.isfunction(obj):
            kind = "function"
            expected = sorted(inspect.signature(obj).parameters)
            actual = entries(doc, "Args:")
            if actual != expected:
                gaps.append(f"{name}: Args expected {expected}, found {actual}")
            if not section(doc, "Returns:"):
                gaps.append(f"{name}: missing Returns")
        elif inspect.isclass(obj):
            kind = "class"
            doc = inspect.cleandoc(vars(obj).get("__doc__") or "")
            if issubclass(obj, BaseException):
                if not doc:
                    gaps.append(f"{name}: missing exception documentation")
            else:
                if issubclass(obj, Enum):
                    members = set(obj.__members__)
                elif is_dataclass(obj):
                    members = {field.name for field in fields(obj)}
                else:
                    members = set(obj._fields)
                actual = entries(doc, "Attributes:")
                if not doc or actual != sorted(members):
                    gaps.append(f"{name}: Attributes expected {sorted(members)}, found {actual}")
                for key, member in vars(obj).items():
                    if key.startswith("_") or key in members:
                        continue
                    if isinstance(member, (classmethod, staticmethod)):
                        member = member.__func__
                    if (inspect.isfunction(member) or isinstance(member, property)) and not member.__doc__:
                        gaps.append(f"{name}.{key}: missing documentation")
        else:
            assert isinstance(obj, tuple), name
            kind = "data"
            sources = Path(ss.__file__).parent / "backtest"
            pattern = rf"^#: \S[^\n]*\n{re.escape(name)}\s*="
            if not any(re.search(pattern, p.read_text(encoding="utf-8"), re.MULTILINE)
                       for p in sources.glob("*.py")):
                gaps.append(f"{name}: missing #: comment on the assignment")
        if [tag for tag, symbol in directives if symbol == name] != [kind]:
            gaps.append(f"{name}: expected one auto{kind} directive")

    assert not gaps, f"{len(gaps)} gaps\n" + "\n".join(gaps)
