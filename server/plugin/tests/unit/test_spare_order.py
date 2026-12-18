"""L1: `spare_order` (change group-admins-and-admin-plugin D15, group-administration "Group admin sets the group's spare
order", "Spare order preview shows people tried first", "Group audit reads in words"): the stored order split into "Try
first" and a strategy, its sentence, and the preview of one routing decision with the people tried first who were
skipped and why. Pure over `routing.explain`, so the preview and the next routing decision agree."""

import dataclasses

from keyconnect_plugin import quota as q
from keyconnect_plugin import routing, spare_order

CLAUDE = "anthropic/claude-sonnet-4-5"
NOW = 1_000_000_000_000
H = 3600_000


def _acct(aid, owner, *, used=10.0, reset_h=24, sharing=True, limit=70, status="active"):
    return q.Account(
        account_id=aid,
        owner=owner,
        group_id="platform",
        plan="subscription_window",
        family="anthropic",
        status=status,
        deployment_id=f"dep-{aid}",
        models=frozenset({CLAUDE}),
        sharing=sharing,
        limit_pct=limit,
        windows=(q.Window("weekly", used_pct=used, reset_ms=NOW + reset_h * H, length_s=7 * 86400, observed_ms=NOW),),
    )


def _world(order, **over):
    accounts = {
        "BEN": _acct("BEN", "ben", used=70.0),  # at its limit for others
        "JOHNNY": _acct("JOHNNY", "johnny", reset_h=52),
        "DEREK": _acct("DEREK", "derek", reset_h=6),
        "MEI": _acct("MEI", "mei", sharing=False),
        **over,
    }
    snap = routing.Snapshot(
        user_id="bob", group_id="platform", accounts=accounts, queue=("spare",), model=CLAUDE, spare_order=tuple(order)
    )
    deps = {a.deployment_id for a in accounts.values()}
    decision, trace = routing.explain(snap, CLAUDE, deps, NOW)
    return snap, decision, trace, deps


def test_parts_and_join_round_trip():
    order = [{"key": "owner", "rank": ["ben", "johnny"]}, *routing.DEFAULT_SPARE_ORDER]
    p = spare_order.parts(order)
    assert (p.pinned, p.strategy) == (("ben", "johnny"), "expiring")
    assert spare_order.join(p.pinned, p.rest) == order
    assert spare_order.parts(list(routing.DEFAULT_SPARE_ORDER)).strategy == "expiring"
    room = [{"key": "headroom", "dir": "desc"}, {"key": "reset", "dir": "asc"}]
    assert spare_order.parts(room).strategy == "room"
    custom = [{"key": "planType", "rank": ["unlimited"]}, {"key": "reset", "dir": "asc"}]
    assert spare_order.parts(custom).strategy == "custom"
    assert spare_order.join((), spare_order.STRATEGIES["room"]) == [dict(e) for e in spare_order.STRATEGIES["room"]]


def test_sentence_names_strategies_and_people_never_key_ids():
    names = {"ben": "Ben Miller", "johnny": "Johnny Lee"}
    assert spare_order.sentence(None) == "Expiring tokens first"
    room = [{"key": "headroom", "dir": "desc"}, {"key": "reset", "dir": "asc"}]
    assert spare_order.sentence(room) == "Most room left first"
    # the rollback order of design D6 reads the same as the strategy (the web editor shows it as that strategy)
    rollback = [{"key": "headroom", "dir": "desc"}]
    assert spare_order.parts(rollback).strategy == "room" and spare_order.sentence(rollback) == "Most room left first"
    assert spare_order.parts(rollback).rest == tuple(rollback)  # kept as stored, never rewritten
    pinned = [{"key": "owner", "rank": ["ben", "johnny"]}, *routing.DEFAULT_SPARE_ORDER]
    assert spare_order.sentence(pinned, names) == "Ben, Johnny first, then expiring tokens first"
    custom = [{"key": "planType", "rank": ["unlimited"]}, {"key": "reset", "dir": "asc"}]
    text = spare_order.sentence(custom)
    assert text == "Plan type, then resets first"
    assert "planType" not in text and "reset," not in text


def test_preview_agrees_with_routing_and_names_skipped_people():
    """Person tried first who cannot answer: Ben is at his limit for others; the preview answers with the next
    account and says Ben's account was skipped, with the reason. Mei shares no account."""
    order = [{"key": "owner", "rank": ["ben", "mei"]}, *routing.DEFAULT_SPARE_ORDER]
    snap, decision, trace, deps = _world(order)
    p = spare_order.preview(decision, trace, order, snap)
    assert p["answer"] == {"account_id": "DEREK", "owner": "derek", "lane": "spare", "tried_first": False}
    assert routing.decide(snap, CLAUDE, deps, NOW).choice.account.account_id == p["answer"]["account_id"]
    assert p["skipped"] == [{"owner": "ben", "account_id": "BEN", "reason": "no_room"}]
    assert p["shares_nothing"] == ["mei"]
    assert p["then"] == ["JOHNNY"]


def test_preview_follows_the_edit():
    """Spare order preview: moving `headroom` above `reset` without saving re-ranks."""
    by_reset = list(routing.DEFAULT_SPARE_ORDER)
    by_room = [{"key": "headroom", "dir": "desc"}, {"key": "reset", "dir": "asc"}]
    over = {"DEREK": _acct("DEREK", "derek", used=40.0, reset_h=6)}
    snap, decision, trace, _ = _world(by_reset, **over)
    assert spare_order.preview(decision, trace, by_reset, snap)["answer"]["account_id"] == "DEREK"
    snap2 = dataclasses.replace(snap, spare_order=tuple(by_room))
    decision2, trace2 = routing.explain(snap2, CLAUDE, {a.deployment_id for a in snap2.accounts.values()}, NOW)
    assert spare_order.preview(decision2, trace2, by_room, snap2)["answer"]["account_id"] == "JOHNNY"


def test_preview_person_tried_first_answers():
    order = [{"key": "owner", "rank": ["johnny"]}, *routing.DEFAULT_SPARE_ORDER]
    snap, decision, trace, _ = _world(order)
    p = spare_order.preview(decision, trace, order, snap)
    assert p["answer"]["account_id"] == "JOHNNY" and p["answer"]["tried_first"] is True
    assert p["skipped"] == [] and p["then"] == ["DEREK"]


def test_preview_with_no_account():
    order = list(routing.DEFAULT_SPARE_ORDER)
    full = {k: _acct(k, o, used=70.0) for k, o in (("BEN", "ben"), ("JOHNNY", "johnny"), ("DEREK", "derek"))}
    snap, decision, trace, _ = _world(order, **full)
    p = spare_order.preview(decision, trace, order, snap)
    assert p["answer"] is None and p["refusal"] == "keyconnect_no_room" and p["then"] == []
