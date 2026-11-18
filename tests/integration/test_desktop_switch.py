"""WP-desktop L2: switching servers from an Open in app link (task 12.65). Both servers are `CaptureProxy`s in
front of the same stack; server B answers its own `/api/public/config` so its issuer is B's origin.
"""

from urllib.parse import quote

import httpx
import pytest
from desktop_kit import CaptureProxy, Driver, Keycloak, build_driver, sign_in
from kcstack import PROXY, wait_until


@pytest.fixture(scope="module")
def keycloak(stack) -> Keycloak:
    build_driver()
    return Keycloak(stack)


def test_switch_server_link(keycloak):
    """12.65 (F421): signed in to A, a link for B: "no" keeps A and sends 0 requests to B; the link again and "yes":
    Keycloak at A shows 0 offline sessions for the device and the sign-in starts at B's issuer."""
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
        assert wait_until(lambda: keycloak.offline_sessions(user[0]) == [], timeout=10)
    finally:
        d.close()
        a.down()
        b.down()
