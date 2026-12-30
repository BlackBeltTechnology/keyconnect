"""L1: route-table enumerations (litellm-admin): no KeyConnect route manages people, versions or settings."""

import pathlib
import re

from keyconnect_api.app import create_app

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
WEB_SRC = pathlib.Path(__file__).resolve().parents[5] / "server/web/src"


def _mutating_routes() -> list[tuple[str, str]]:
    paths = create_app().openapi()["paths"]
    return [(m.upper(), p) for p, ops in paths.items() for m in ops if m.upper() in MUTATING]


PLUGIN = "/kc-plugin/api/"  # realm admins' writes live in the LiteLLM plugin (group-admins-and-admin-plugin D16/D21)


def _offenders(pattern: str) -> list[tuple[str, str]]:
    return [(m, p) for m, p in _mutating_routes() if re.search(pattern, p) and not p.startswith(PLUGIN)]


# group-admins-and-admin-plugin: KeyConnect owns membership (keyconnect-owns-membership removed "People and groups are
# managed in Keycloak"); group admins change their own group only under `/api/web/group/` (scope from the records).
GROUP_ADMIN_PREFIX = "/api/web/group/"


def test_no_route_mutates_users_groups_or_roles():
    """X145 (5.87), as amended: no route manages people, groups or roles except the plugin class (realm admins work
    in the KeyConnect plugin) and the group admin's own-group routes."""
    assert _mutating_routes()  # the enumeration sees the real table
    found = _offenders(r"/(users?|groups?|roles?|members?|admins?)(/|$)")
    assert found and all(p.startswith(GROUP_ADMIN_PREFIX) for _, p in found)


def test_no_route_changes_a_version():
    """X146 (5.88): gateway updates are pull requests; neither the api nor the web client can trigger one."""
    assert _offenders(r"(version|upgrade|update|release|deploy|image)") == []
    calls = {
        m.group(1)
        for f in WEB_SRC.rglob("*.js")
        if "__tests__" not in f.parts and "vendor" not in f.parts
        for m in re.finditer(r"[\"'`](/api/[^\"'`?$]*)", f.read_text())
    }
    assert calls and not [c for c in calls if re.search(r"(version|upgrade|update|release|deploy)", c)]


def test_no_route_writes_settings():
    """X147 (5.89): Keycloak connection, model sources, benchmark key, notifications and sharing defaults
    change through git (`keyconnect.yaml`, environment), never through a route."""
    pattern = r"(settings|config|keycloak/(connection|client)|sources|benchmark|alert|webhook|defaults|smtp)"
    # not deployment settings: a group's own rules within the realm bounds (group admins) and the realm's invite link
    # maximum (admin-plugin "Invite link maximum", realm admins); sharing defaults stay in git
    allowed = {("PUT", "/api/web/group/settings"), ("PUT", "/api/web/invite-links/settings")}
    assert set(_offenders(pattern)) == allowed
    notifications = [(m, p) for m, p in _mutating_routes() if "notification" in p]
    assert notifications == [("PUT", "/api/app/me/notifications")]  # a user's own toggles, not a setting
