"""desktop-remember-servers L2 on the real Keycloak.

Task 1.1 (gate): adding a second person on the same server is a fresh (`prompt=login`) sign-in in the same system
browser. Two separate drivers stand for the two accounts, so no app logic revokes anything: the test shows what
Keycloak itself does to the first person's offline session.
"""

import httpx
import pytest
from desktop_kit import DESKTOP_CLIENT, Driver, Keycloak, build_driver, sign_in
from kcstack import PROXY, wait_until
from test_desktop_keep_server import Browser, capture, me, start, web_session


@pytest.fixture(scope="module")
def keycloak(stack) -> Keycloak:
    build_driver()
    return Keycloak(stack)


def resume(d: Driver, server) -> None:
    """App restart on the stored session; the next API call has to refresh it at Keycloak."""
    r = d.send("restart", issuer=server.issuer, client_id=DESKTOP_CLIENT)
    assert r.get("ok"), r


@pytest.mark.parametrize("browser_session", [True, False], ids=["web-session", "app-only"])
def test_second_person_keeps_first_offline_session(keycloak, browser_session):
    """Ben signs in (attached to a web-client browser session, or alone); Priya is added with a fresh sign-in in the
    same browser through "Use a different account". Ben's offline session must survive and still refresh."""
    server, br = capture(), Browser()
    ben_app, priya_app = Driver(), Driver()
    ben, priya = keycloak.user("ben"), keycloak.user("priya")
    try:
        if browser_session:
            web_session(br, ben)
        kind, nxt = br.open(start(ben_app, server, fresh=False))
        if kind == "form":
            nxt = br.log_in(nxt, ben[1], ben[2])
        httpx.get(nxt, timeout=10)
        assert ben_app.answer() == {"ok": True}
        assert me(ben_app)["user_id"] == ben[0]
        assert len(keycloak.offline_sessions(ben[0])) == 1

        kind, action = br.open(start(priya_app, server, fresh=True))
        assert kind == "form"
        if "Use a different account" in br.page:
            action = br.different_account()
        httpx.get(br.log_in(action, priya[1], priya[2]), timeout=10)
        assert priya_app.answer() == {"ok": True}
        assert me(priya_app)["user_id"] == priya[0]

        assert len(keycloak.offline_sessions(ben[0])) == 1, "Priya's sign-in ended Ben's offline session"
        resume(ben_app, server)
        assert me(ben_app)["user_id"] == ben[0], "Ben's stored session no longer refreshes"
        assert len(keycloak.offline_sessions(priya[0])) == 1
    finally:
        ben_app.close()
        priya_app.close()
        server.down()


def switch(d: Driver, server, user_id: str) -> dict:
    return d.send("switch", server=server.origin, user_id=user_id, issuer=server.issuer, client_id=DESKTOP_CLIENT)


def test_two_people_on_one_server_switch_without_browser(keycloak):
    """Task 5.2: Ben, then Add account as Priya (fresh) in one app: two offline sessions; back to Ben without a browser
    sign-in; Sign out of Priya revokes only hers."""
    server, br, d = capture(), Browser(), Driver()
    ben, priya = keycloak.user("ben"), keycloak.user("priya")
    try:
        kind, action = br.open(start(d, server, fresh=False))
        httpx.get(br.log_in(action, ben[1], ben[2]) if kind == "form" else action, timeout=10)
        assert d.answer() == {"ok": True}
        kind, action = br.open(start(d, server, fresh=True))
        assert kind == "form"
        if "Use a different account" in br.page:
            action = br.different_account()
        httpx.get(br.log_in(action, priya[1], priya[2]), timeout=10)
        assert d.answer() == {"ok": True}
        assert me(d)["user_id"] == priya[0]
        assert len(keycloak.offline_sessions(ben[0])) == 1 and len(keycloak.offline_sessions(priya[0])) == 1

        assert switch(d, server, ben[0]) == {"ok": True}, "Ben's stored session resumes without a browser sign-in"
        assert me(d)["user_id"] == ben[0]

        assert switch(d, server, priya[0]) == {"ok": True}
        assert d.send("sign_out", retry_ms=300)["ok"]
        assert wait_until(lambda: keycloak.offline_sessions(priya[0]) == [], timeout=20)
        assert len(keycloak.offline_sessions(ben[0])) == 1
        assert switch(d, server, ben[0]) == {"ok": True}
        assert me(d)["user_id"] == ben[0]
    finally:
        d.close()
        server.down()


def test_two_servers_switch_back_and_offline_sign_out(keycloak):
    """Task 5.3: Ben on A and on B (two `CaptureProxy`s): A -> B -> A without a browser sign-in; Sign out on B while
    B is down is queued and revoked once B is back; A keeps its session."""
    a, b = capture(), capture()
    b.stubs[("GET", "/api/public/config")] = (
        200,
        {**httpx.get(f"{PROXY}/api/public/config").json(), "issuer": b.issuer},
    )
    d, ben = Driver(), keycloak.user("ben")
    try:
        for server in (a, b):
            assert sign_in(d, server, ben)["answer"] == {"ok": True}
        assert len(keycloak.offline_sessions(ben[0])) == 2
        assert switch(d, a, ben[0]) == {"ok": True}
        assert me(d)["user_id"] == ben[0]
        assert switch(d, b, ben[0]) == {"ok": True}
        assert me(d)["user_id"] == ben[0]
        b.down()
        assert d.send("sign_out", retry_ms=300) == {"ok": True, "retrying": True}
        assert len(keycloak.offline_sessions(ben[0])) == 2
        b.up()
        assert d.event(timeout=15) == {"event": "revoked"}
        assert wait_until(lambda: len(keycloak.offline_sessions(ben[0])) == 1, timeout=10)
        assert switch(d, a, ben[0]) == {"ok": True}
        assert me(d)["user_id"] == ben[0]
    finally:
        d.close()
        a.down()
        b.down()


def test_realm_offline_session_idle_timeout(keycloak):
    """Task 5.4: the bound dormant accounts rely on (design.md Risks): the realm's offline session idle timeout, set
    to 90 days with no max lifespan by never-sign-users-out D5 (the app refreshes every account at least daily)."""
    realm = keycloak.admin.get("").json()
    assert realm["offlineSessionIdleTimeout"] == 90 * 24 * 3600
    assert realm["offlineSessionMaxLifespanEnabled"] is False
