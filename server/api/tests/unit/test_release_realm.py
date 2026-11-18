"""E495 (13.15): the shipped realm export's `keyconnect-admin` is a composite with the realm-management roles to
manage people and groups, and nothing that changes the realm itself. Keycloak has no `manage-groups` role: group
management is part of `manage-users` (WP-sync decision); `query-groups` lists them. A member at `kcadmin.` gets
403 at the gate (tests/integration/test_websec_gate.py::test_member_is_refused_by_the_gate)."""

import json
from pathlib import Path

REALM = Path(__file__).resolve().parents[4] / "ops/keycloak/realm/keyconnect-realm.json"


def test_admin_role_is_people_and_groups_management_only():
    realm = json.loads(REALM.read_text())
    role = next(r for r in realm["roles"]["realm"] if r["name"] == "keyconnect-admin")
    assert role["composite"] is True
    rm = set(role["composites"]["client"]["realm-management"])
    assert {"manage-users", "view-users", "query-groups"} <= rm
    assert not rm & {"manage-realm", "realm-admin", "manage-clients", "manage-authorization", "impersonation"}
    assert set(role["composites"]) == {"client"}  # no realm-role composites (e.g. member roles stay separate)


def test_password_policy_and_brute_force_detection():
    """Security review 14.2 M6: Keycloak owns the password policy (D14); members have no second factor."""
    realm = json.loads(REALM.read_text())
    policy = {p.strip() for p in realm["passwordPolicy"].split(" and ")}
    assert {"length(12)", "notUsername", "notEmail", "passwordHistory(3)"} <= policy
    assert realm["bruteForceProtected"] is True
    assert realm["failureFactor"] <= 10 and realm["permanentLockout"] is False
