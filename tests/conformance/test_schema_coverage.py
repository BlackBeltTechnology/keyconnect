"""Conformance meta-test: every Responses input item type has an outcome and a test (4.22, E187). No stack needed."""

from keyconnect_plugin import capabilities as cap
from schema_coverage import gaps, outcomes
from test_passthrough import BRIDGED_SHAPES, NATIVE_SHAPES


def test_e187_meta_test_names_untested_and_undeclared_types():
    # 4.22 (E187): foo_call declared passthrough but untested, bar_call without an outcome -> both named
    schema = ["message", "foo_call", "bar_call"]
    declared = {"message": {"native": "passthrough"}, "foo_call": {"native": "passthrough"}}
    problems = gaps(schema, declared, {"passthrough": ["message"]})
    assert problems == ["bar_call: no outcome", "foo_call: native passthrough has no test"]


def test_every_responses_item_type_has_an_outcome_and_a_test():
    tested = {
        "passthrough": NATIVE_SHAPES,
        "rejected": [t for t in BRIDGED_SHAPES if t not in cap.BRIDGED_ITEMS],
        "bridged": [t for t in BRIDGED_SHAPES if t in cap.BRIDGED_ITEMS],
    }
    assert gaps(cap.RESPONSES_ITEMS, outcomes(), tested) == []
