"""L1: a group account (change group-admins-and-admin-plugin D24) routes only through the group's spare tokens, up to
its limit of 100% (no owner keeps a share for themselves), for every member; it is in nobody's own queue items."""

from keyconnect_plugin import quota as q
from keyconnect_plugin import routing

CLAUDE = "anthropic/claude-sonnet-4-5"
NOW = 1_000_000_000_000
H = 3600_000


def _team(used: float) -> q.Account:
    return q.Account(
        account_id="TEAM",
        owner="",  # mirrored owner of a group account
        group_id="platform",
        plan="subscription_window",
        family="anthropic",
        deployment_id="dep-TEAM",
        models=frozenset({CLAUDE}),
        sharing=True,
        limit_pct=100,
        windows=(q.Window("weekly", used_pct=used, reset_ms=NOW + 24 * H, length_s=7 * 86400, observed_ms=NOW),),
    )


def _decide(user: str, used: float, queue=("spare",)):
    accounts = {"TEAM": _team(used)}
    snap = routing.Snapshot(user_id=user, group_id="platform", accounts=accounts, queue=queue, model=CLAUDE)
    return routing.explain(snap, CLAUDE, {"dep-TEAM"}, NOW)


def test_member_request_uses_the_group_account_through_the_spare_tokens():
    d, trace = _decide("bob", used=90.0)  # past an owner's highest limit (80), within the group account's 100
    assert d.choice is not None and d.choice.account.account_id == "TEAM" and d.choice.lane == "spare"
    assert [t["reason"] for t in trace] == ["spare"]


def test_group_account_full_at_its_limit():
    d, _ = _decide("bob", used=100.0)
    assert d.choice is None and d.refusal is not None and d.refusal.code == "keyconnect_no_room"


def test_not_anybodys_own_account():
    """An `own:` item naming it (a forged queue) never serves as own: nobody owns it; the spare tokens still do."""
    d, trace = _decide("bob", used=10.0, queue=("own:TEAM",))
    assert trace[0] == {"item": "own:TEAM", "account_id": "TEAM", "ok": False, "reason": "closed"}
    assert d.choice is not None and d.choice.lane == "spare"
