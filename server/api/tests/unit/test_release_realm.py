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
    assert {"length(8)", "notUsername", "notEmail", "passwordHistory(3)"} <= policy
    assert realm["bruteForceProtected"] is True
    assert realm["failureFactor"] <= 10 and realm["permanentLockout"] is False


def test_passkeys_are_the_main_sign_in():
    """Passkeys (Keycloak's passwordless WebAuthn policy with passkeys on): the sign-in form offers autofill and
    "Use a passkey"; user verification and a discoverable (resident) key are required; the RP ID is the configured
    domain (`KC_REALM_DOMAIN` = `KEYCONNECT_DOMAIN`, no port), so a passkey works on every KeyConnect host."""
    realm = json.loads(REALM.read_text())
    assert realm["webAuthnPolicyPasswordlessPasskeysEnabled"] is True
    assert realm["webAuthnPolicyPasswordlessUserVerificationRequirement"] == "required"
    # a discoverable (resident) key: `webAuthnPolicyPasswordlessResidentKey` "required" is Keycloak's default and stays
    # out of the file (keycloak-config-cli's 26.5 model refuses the field, `RequireResidentKey` is deprecated);
    # tests/integration/test_sync_realm.py reads it from the running realm
    assert "webAuthnPolicyPasswordlessResidentKey" not in realm
    assert "webAuthnPolicyPasswordlessRequireResidentKey" not in realm
    assert realm["webAuthnPolicyPasswordlessRpId"] == "${KC_REALM_DOMAIN}"
    assert realm["webAuthnPolicyPasswordlessRpEntityName"] == "KeyConnect"


def _flows(realm: dict) -> dict:
    return {f["alias"]: f for f in realm["authenticationFlows"]}


def _steps(flow: dict) -> list[tuple[str, str, str | None]]:
    """(authenticator or sub-flow alias, requirement, config alias) in priority order."""
    ex = sorted(flow["authenticationExecutions"], key=lambda e: e["priority"])
    return [(e.get("authenticator") or e["flowAlias"], e["requirement"], e.get("authenticatorConfig")) for e in ex]


def test_passkey_sign_in_is_level_2_and_password_keeps_its_second_factor():
    """Step-up flow (`acr.loa.map` pwd=1, mfa=2): a passkey on the sign-in form skips both second-factor steps, so
    it reaches level 2 on its own; a password sign-in asks OTP if configured (level 1, then not again at level 2) and
    OTP or a passkey at level 2 (max age 0: a remembered device needs a fresh second factor). Built-in only."""
    realm = json.loads(REALM.read_text())
    assert json.loads(realm["attributes"]["acr.loa.map"]) == {"pwd": 1, "mfa": 2}
    flows, conf = _flows(realm), {c["alias"]: c["config"] for c in realm["authenticatorConfig"]}
    assert _steps(flows["keyconnect level 1"]) == [
        ("conditional-level-of-authentication", "REQUIRED", "keyconnect-loa1"),
        ("auth-username-password-form", "REQUIRED", None),
        ("keyconnect level 1 otp", "CONDITIONAL", None),
    ]
    assert _steps(flows["keyconnect level 1 otp"]) == [
        ("conditional-user-configured", "REQUIRED", None),
        ("conditional-credential", "REQUIRED", "keyconnect-no-passkey"),
        ("auth-otp-form", "REQUIRED", None),
    ]
    assert _steps(flows["keyconnect level 2"]) == [
        ("conditional-level-of-authentication", "REQUIRED", "keyconnect-loa2"),
        ("keyconnect level 2 done", "CONDITIONAL", None),
        ("keyconnect level 2 factor", "CONDITIONAL", None),
        ("keyconnect level 2 enrol", "CONDITIONAL", None),
    ]
    # a level whose conditional sub-flows all evaluate false fails in Keycloak: "done" lets level 2 succeed when this
    # sign-in already used a passkey (form) or the level 1 OTP code
    assert _steps(flows["keyconnect level 2 done"]) == [
        ("conditional-credential", "REQUIRED", "keyconnect-second-factor-used"),
        ("allow-access-authenticator", "REQUIRED", None),
    ]
    assert _steps(flows["keyconnect level 2 factor"]) == [
        ("conditional-credential", "REQUIRED", "keyconnect-no-second-factor"),
        ("conditional-user-configured", "REQUIRED", None),
        ("auth-otp-form", "ALTERNATIVE", None),
        ("webauthn-authenticator-passwordless", "ALTERNATIVE", None),
    ]
    # an admin with neither still has to set up an authenticator app at level 2 (Keycloak's CONFIGURE_TOTP)
    assert _steps(flows["keyconnect level 2 enrol"]) == [
        ("conditional-credential", "REQUIRED", "keyconnect-no-second-factor-enrol"),
        ("auth-otp-form", "REQUIRED", None),
    ]
    # conditions are true when this sign-in used none of the credentials (`included` false): no OTP after a passkey;
    # level 2 asks nothing more after a passkey or the level 1 OTP code (a cookie sign-in used neither)
    assert conf["keyconnect-no-passkey"] == {"credentials": "webauthn-passwordless", "included": "false"}
    assert conf["keyconnect-second-factor-used"] == {"credentials": "webauthn-passwordless##otp", "included": "true"}
    for alias in ("keyconnect-no-second-factor", "keyconnect-no-second-factor-enrol"):
        assert conf[alias] == {"credentials": "webauthn-passwordless##otp", "included": "false"}
    assert conf["keyconnect-loa2"] == {"loa-condition-level": "2", "loa-max-age": "0"}


def test_group_admin_role_has_no_keycloak_rights_and_writes_reuse_kc_sessions():
    """Change group-admins-and-admin-plugin 3.1 (identity "Group admin role in the realm export", design D3)."""
    realm = json.loads(REALM.read_text())
    role = next(r for r in realm["roles"]["realm"] if r["name"] == "keyconnect-group-admin")
    assert not role.get("composite") and not role.get("composites")
    sa = next(u for u in realm["users"] if u["username"] == "service-account-kc-sessions")
    assert sa["clientRoles"] == {"realm-management": ["manage-users", "view-users"]}
    assert not any(c["clientId"] == "kc-group-admin" for c in realm["clients"])
