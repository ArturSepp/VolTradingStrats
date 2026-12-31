"""Guard against silent losses of preset, generic, or external log coverage."""
import hashlib
import json
import sys
from xml.etree import ElementTree

suites = {
    "engine": (379, "9928113178e90c97516505f34d816113623905c5d696c96a6ffb7988b9eff9a6"),
    "paper": (105, "d22ad77e09920fbad0017b69bfa8ee506446e2c9dabf58542c5237f6e193e22e"),
}
suite = sys.argv[2] if len(sys.argv) > 2 else "engine"
count, expected_digest = suites[suite]
cases = list(ElementTree.parse(sys.argv[1]).iter("testcase"))
if len(cases) != count or any(t.tag in {"error", "failure", "skipped"} for c in cases for t in c):
    raise SystemExit("Incomplete offline suite")
identities = sorted((case.get("classname", ""), case.get("name", "")) for case in cases)
if len(set(identities)) != len(identities):
    raise SystemExit("Duplicate offline test")
# Rebaseline the reviewed collection after an intentional test change.
collection = json.dumps(identities, separators=(",", ":")).encode()
if hashlib.sha256(collection).hexdigest() != expected_digest:
    raise SystemExit("Offline test inventory changed")
print(f"Verified {count} {suite} test identities")
if suite == "paper":
    sys.exit(0)
for required in (
    "test_readme_examples",
    "test_inverse_figure",
    "test_tutorial_helper_is_the_only_permitted_sibling",
    "test_every_window_includes_settlement_and_uses_iv_less_realised",
    "test_raw_coin_flows_include_carry_boundaries_and_last_liquidation",
    "test_minimum_tenor_exact_longer_and_absent",
    "test_enumerated_pairs_generic_legs_and_preset",
    "test_rebuild_hedges_cash_flows_and_compounding",
    "test_four_tickets_match_independent_strangle_and_straddle",
    "test_intrinsic_at_and_between_every_strike",
    "test_net_hedge_turnover_fees_and_one_settlement_per_roll",
    "test_require_single_mit_expression",
    "test_p2a_single_call_and_generic_constructor_agree_in_all_five_views",
    "test_two_rolls_exact_views_tickers_quantities_and_signed_mark_pnl",
    "test_native_oca_exact_fills_and_usd_nav",
    "test_eight_independent_events_match_canonical_trades_and_all_345_nav",
):
    matches = sum(c.get("name").split("[")[0] == required for c in cases)
    if not matches:
        raise SystemExit("Missing " + required)
    print(required, matches, "passed")
