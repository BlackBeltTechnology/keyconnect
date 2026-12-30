"""The shipped realm export (release-deployment): Keycloak only authenticates (keyconnect-owns-membership 3.3): no
KeyConnect roles, no `kc-sync`, no event listener; sign-up without mails; `kc-sessions`
holds only manage-users, view-users and view-events. Password policy, brute force and passkeys as before. Both realm
files (image import and realm-sync) are the same."""

import json
from pathlib import Path

REALM = Path(__file__).resolve().parents[4] / "ops/keycloak/realm/keyconnect-realm.json"


SYNC = (
    Path(__file__).resolve().parents[4] / "docs/deploy/examples/_shared/modules/realm-sync/realm/keyconnect-realm.json"
)


def test_keycloak_only_authenticates():
    realm = json.loads(REALM.read_text())
    assert not [r for r in realm.get("roles", {}).get("realm", []) if r["name"].startswith("keyconnect-")]
    assert not any(c["clientId"] == "kc-sync" for c in realm["clients"])
    assert not any(u.get("serviceAccountClientId") == "kc-sync" for u in realm.get("users", []))
    assert "keyconnect-events" not in realm.get("eventsListeners", [])
    assert not realm.get("groups")
    sa = next(u for u in realm["users"] if u["username"] == "service-account-kc-sessions")
    assert sa["clientRoles"] == {"realm-management": ["manage-users", "view-users", "view-events"]}
    # the admin sign-in failure alert reads these (security/alerts.py)
    assert realm["eventsEnabled"] is True and "LOGIN_ERROR" in realm["enabledEventTypes"]


def test_sign_up_needs_no_mail_server():
    """group-admins-and-admin-plugin D5: no confirmation or reset mails; an invite link admits people."""
    realm = json.loads(REALM.read_text())
    assert realm["registrationAllowed"] is True and realm["verifyEmail"] is False
    assert realm["registrationEmailAsUsername"] is True  # no Username field: people sign in with their email
    assert realm["loginWithEmailAllowed"] is True and realm["duplicateEmailsAllowed"] is False
    assert realm["resetPasswordAllowed"] is False and "smtpServer" not in realm


def test_image_import_and_realm_sync_ship_the_same_realm():
    assert json.loads(REALM.read_text()) == json.loads(SYNC.read_text())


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


def test_one_check_signs_in_and_level_2_is_a_passkey_or_a_code():
    """Step-up flow (`acr.loa.map` pwd=1, mfa=2), group-admins-and-admin-plugin 8.3: level 1 is one check, a passkey
    (form autofill / "Use a passkey") or a password, never a code, for everyone. Level 2 (requested by the gate only
    when a realm admin's recorded second check is older than KEYCONNECT_ADMIN_CHECK_DAYS) is a passkey sign-in on its
    own, or a password plus an authenticator code; max age 0: Keycloak's level age lives only in one SSO session,
    so KeyConnect keeps the period. Built-in only."""
    realm = json.loads(REALM.read_text())
    assert json.loads(realm["attributes"]["acr.loa.map"]) == {"pwd": 1, "mfa": 2}
    flows, conf = _flows(realm), {c["alias"]: c["config"] for c in realm["authenticatorConfig"]}
    assert _steps(flows["keyconnect level 1"]) == [
        ("conditional-level-of-authentication", "REQUIRED", "keyconnect-loa1"),
        ("auth-username-password-form", "REQUIRED", None),
    ]
    assert "keyconnect level 1 otp" not in flows and "keyconnect-no-passkey" not in conf
    assert _steps(flows["keyconnect level 2"]) == [
        ("conditional-level-of-authentication", "REQUIRED", "keyconnect-loa2"),
        ("keyconnect level 2 done", "CONDITIONAL", None),
        ("keyconnect level 2 factor", "CONDITIONAL", None),
        ("keyconnect level 2 enrol", "CONDITIONAL", None),
    ]
    # a level whose conditional sub-flows all evaluate false fails in Keycloak: "done" lets level 2 succeed when this
    # sign-in already used a passkey (sign-in form)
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
    # conditions are true when this sign-in used none of the credentials (`included` false): no code after a passkey
    # (a cookie sign-in used neither, so a step-up asks for one)
    assert conf["keyconnect-second-factor-used"] == {"credentials": "webauthn-passwordless##otp", "included": "true"}
    for alias in ("keyconnect-no-second-factor", "keyconnect-no-second-factor-enrol"):
        assert conf[alias] == {"credentials": "webauthn-passwordless##otp", "included": "false"}
    assert conf["keyconnect-loa2"] == {"loa-condition-level": "2", "loa-max-age": "0"}


def test_sign_up_counts_as_a_level_1_sign_in():
    """easy-first-sign-in D4: Keycloak's own registration flow records no level, so "Add a passkey" right after it asked
    for the new password again. Ours is that flow (same form, password required) plus level 1, never level 2, with the
    sign-in's max age."""
    realm = json.loads(REALM.read_text())
    assert realm["registrationFlow"] == "keyconnect registration"
    flows, conf = _flows(realm), {c["alias"]: c["config"] for c in realm["authenticatorConfig"]}
    assert _steps(flows["keyconnect registration"]) == [
        ("registration-page-form", "REQUIRED", None),
        ("keyconnect registration level 1", "CONDITIONAL", None),
    ]
    assert _steps(flows["keyconnect registration form"]) == [
        ("registration-user-creation", "REQUIRED", None),
        ("registration-password-action", "REQUIRED", None),
    ]
    assert _steps(flows["keyconnect registration level 1"]) == [
        ("conditional-level-of-authentication", "REQUIRED", "keyconnect-registration-loa1"),
        ("allow-access-authenticator", "REQUIRED", None),
    ]
    assert conf["keyconnect-registration-loa1"] == conf["keyconnect-loa1"]


def test_sign_up_fields_have_readable_labels():
    """Without a display name Keycloak's form shows the raw attribute name ("firstName"). Plain text, not Keycloak's
    `${firstName}`: realm-sync resolves every `${...}` in the file and stops at an unknown one."""
    realm = json.loads(REALM.read_text())
    profile = realm["components"]["org.keycloak.userprofile.UserProfileProvider"][0]["config"]["kc.user.profile.config"]
    names = {a["name"]: a.get("displayName") for a in json.loads(profile[0])["attributes"]}
    assert [names[f] for f in ("username", "email", "firstName", "lastName")] == [
        "Username",
        "Email",
        "First name",
        "Last name",
    ]


def test_authenticator_entry_names_the_install():
    """The TOTP issuer is the realm display name: "KeyConnect (<domain>)", so one authenticator app holds several
    installs side by side (web-security "Two installs in one authenticator")."""
    realm = json.loads(REALM.read_text())
    assert realm["displayName"] == "KeyConnect (${KC_REALM_DOMAIN})"


def test_sign_in_clients_ask_for_one_check_by_default():
    """Without `acr_values` Keycloak would run every level the user has credentials for (a member with an
    authenticator app was asked for a code): the sign-in clients default to level 1 (`pwd`); only the gate asks for
    level 2, and only when the admin's recorded second check is due (8.3)."""
    realm = json.loads(REALM.read_text())
    clients = {c["clientId"]: c for c in realm["clients"]}
    for cid in ("kc-web", "kc-desktop", "kc-gate", "litellm-admin"):
        assert clients[cid]["attributes"]["default.acr.values"] == "pwd", cid


def test_desktop_offline_sessions_idle_90_days_without_max_lifespan():
    """never-sign-users-out D5 (web-security "Keycloak realm session values are fixed"): the app refreshes daily, so
    only 90 days without the app running end its offline session; no max lifespan."""
    for path in (REALM, SYNC):
        r = json.loads(path.read_text())
        assert r["offlineSessionIdleTimeout"] == 90 * 86400, path
        assert r["offlineSessionMaxLifespanEnabled"] is False, path


def test_refresh_tokens_rotate_with_one_reuse():
    """never-sign-users-out (user decision): rotation with reuse detection stays on, and one reuse lets the desktop app
    retry a refresh whose answer it lost (network cut, sleep) or could not save; a second reuse ends the session."""
    for path in (REALM, SYNC):
        r = json.loads(path.read_text())
        assert r["revokeRefreshToken"] is True, path
        assert r["refreshTokenMaxReuse"] == 1, path
