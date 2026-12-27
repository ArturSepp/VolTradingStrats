"""Guard against silent losses of preset, generic, or external log coverage."""
import hashlib
import json
import sys
from xml.etree import ElementTree

cases = list(ElementTree.parse(sys.argv[1]).iter("testcase"))
if len(cases) != 351 or any(t.tag in {"error", "failure", "skipped"} for c in cases for t in c):
    raise SystemExit("Incomplete offline suite")
identities = sorted((case.get("classname", ""), case.get("name", "")) for case in cases)
if len(set(identities)) != len(identities):
    raise SystemExit("Duplicate offline test")
# Rebaseline the reviewed collection after an intentional test change.
collection = json.dumps(identities, separators=(",", ":")).encode()
if hashlib.sha256(collection).hexdigest() != "583a9e9af48de511d308fff4f1bda2ba1e6095c9b4574b2a8fb6c3a505f4995c":
    raise SystemExit("Offline test inventory changed")
for required in (
    "test_readme_examples",
    "test_inverse_figure",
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
