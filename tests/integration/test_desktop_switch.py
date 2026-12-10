"""WP-desktop L2: switching servers from an Open in app link (task 12.65). Both servers are `CaptureProxy`s in
front of the same stack; server B answers its own `/api/public/config` so its issuer is B's origin.
"""

from urllib.parse import quote

import httpx
import pytest
import redis
from desktop_kit import DESKTOP_CLIENT, CaptureProxy, Driver, Keycloak, build_driver, sign_in
from kcstack import PROXY, REDIS_KC_PORT, wait_until
from test_sync_events import full_sync, mirror_group, new_group


@pytest.fixture(scope="module")
def keycloak(stack) -> Keycloak:
    build_driver()
    return Keycloak(stack)


def test_switch_server_link(keycloak):
    """12.65 (F421) / desktop-remember-servers: signed in to A, a link for B: "no" keeps A and sends 0 requests to B;
    the link again and "yes": the sign-in starts at B's issuer and A keeps its offline session (switching never
    revokes; the account stays remembered)."""
    a, b = CaptureProxy(), CaptureProxy()
    b.stubs[("GET", "/api/public/config")] = (
        200,
        {**httpx.get(f"{PROXY}/api/public/config").json(), "issuer": b.issuer},
    )
    d = Driver()
    user = keycloak.user()
    try:
        assert sign_in(d, a, user)["answer"] == {"ok": True}
        assert len(keycloak.offline_sessions(user[0])) == 1
        https_b = b.origin.replace("http://", "https://")  # links name https servers; `via` is B's plain origin
        link = f"keyconnect://open?server={quote(https_b, safe='')}"
        assert d.send("link", url=link)["next"].startswith("Switch(")
        assert d.send("answer_link", yes=False) == {"ok": True}
        assert d.send("call", method="GET", path="/api/app/me").get("ok") is True  # still on A
        assert b.requests == []
        assert d.send("link", url=link)["next"].startswith("Switch(")
        assert d.send("answer_link", yes=True, via=b.origin) == {"ok": True}
        url = d.event()["url"]
        assert url.startswith(f"{b.issuer}/protocol/openid-connect/auth?"), url
        assert not wait_until(lambda: keycloak.offline_sessions(user[0]) == [], timeout=3)
        assert len(keycloak.offline_sessions(user[0])) == 1
    finally:
        d.close()
        a.down()
        b.down()


def test_min_app_version(keycloak):
    """12.38 (E481): `minAppVersion` 0.10.0; apps 0.9.9, 0.10.0 and 0.10.1 start and call `/api/app/accounts`:
    0.9.9 shows must-update and makes 0 `/api/app/*` calls; 0.10.0 and 0.10.1 work."""
    drivers = {v: build_driver(v) for v in ("0.9.9", "0.10.0", "0.10.1")}
    build_driver()  # leave the plain driver for the other modules
    gid = new_group(keycloak.admin, "minver")  # `/api/app/accounts` needs exactly one group
    rkc = redis.Redis(port=REDIS_KC_PORT, decode_responses=True)
    for version, path in drivers.items():
        server = CaptureProxy()
        config = httpx.get(f"{PROXY}/api/public/config").json()
        server.stubs[("GET", "/api/public/config")] = (
            200,
            {**config, "issuer": server.issuer, "min_app_version": "0.10.0"},
        )
        d = Driver(path)
        try:
            user = keycloak.user()
            keycloak.admin.put(f"/users/{user[0]}/groups/{gid}").raise_for_status()
            if not wait_until(lambda: mirror_group(rkc, user[0]) == ("one", gid), timeout=20):  # noqa: B023
                full_sync()
                assert wait_until(lambda: mirror_group(rkc, user[0]) == ("one", gid), timeout=20)  # noqa: B023
            assert sign_in(d, server, user)["answer"] == {"ok": True}
            started = d.send("restart", issuer=server.issuer, client_id=DESKTOP_CLIENT)
            assert started["version"] == version
            assert started["must_update"] is (version == "0.9.9"), started
            before = len(server.requests)
            r = d.send("call", method="GET", path="/api/app/accounts")
            app_calls = [x for x in server.requests[before:] if x["path"].startswith("/api/app/")]
            if version == "0.9.9":
                assert r == {"error": "must_update"} and app_calls == []
            else:
                assert (
                    r.get("ok") is True
                    and {k.lower(): v for k, v in app_calls[0]["headers"].items()}["x-keyconnect-app"] == version
                )
        finally:
            d.close()
            server.down()
