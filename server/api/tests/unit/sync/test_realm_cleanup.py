"""keyconnect-owns-membership 3.3 (D9, D3): the one-time realm cleanup before realm-sync applies the new realm file.

realm-sync is `no-delete`, so the old KeyConnect roles and the `kc-sync` client are deleted by name; users that exist
while registration is still off (vetted by the 0.4.0 admins) get `emailVerified=true` once, so no verify-email step
locks them out. Idempotent: a second run (registration on) changes nothing.
"""

import json

import httpx
from keyconnect_api.identity import realm_cleanup

BASE = "http://keycloak:8080/auth"


class FakeAdmin:
    def __init__(self, registration: bool = False):
        self.realm = {"realm": "keyconnect", "registrationAllowed": registration}
        self.roles = {"keyconnect-admin", "keyconnect-group-admin", "offline_access"}
        self.clients = {"id-sync": "kc-sync", "id-web": "kc-web"}
        self.users = {
            f"u{i}": {"id": f"u{i}", "email": f"u{i}@example.com", "emailVerified": i % 2 == 0} for i in range(120)
        }
        self.users["u-noemail"] = {"id": "u-noemail", "emailVerified": False}
        self.writes: list[tuple[str, str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/auth")
        if path == "/realms/master/protocol/openid-connect/token":
            return httpx.Response(200, json={"access_token": "t"})
        assert request.headers["authorization"] == "Bearer t"
        r = "/admin/realms/keyconnect"
        if request.method == "GET" and path == r:
            return httpx.Response(200, json=self.realm)
        if request.method == "DELETE" and path.startswith(f"{r}/roles/"):
            name = path.rsplit("/", 1)[1]
            self.writes.append(("DELETE", path))
            if name not in self.roles:
                return httpx.Response(404)
            self.roles.discard(name)
            return httpx.Response(204)
        if request.method == "GET" and path == f"{r}/clients":
            cid = request.url.params["clientId"]
            return httpx.Response(200, json=[{"id": k, "clientId": v} for k, v in self.clients.items() if v == cid])
        if request.method == "DELETE" and path.startswith(f"{r}/clients/"):
            self.writes.append(("DELETE", path))
            self.clients.pop(path.rsplit("/", 1)[1])
            return httpx.Response(204)
        if request.method == "GET" and path == f"{r}/users":
            first, mx = int(request.url.params["first"]), int(request.url.params["max"])
            return httpx.Response(200, json=list(self.users.values())[first : first + mx])
        if request.method == "PUT" and path.startswith(f"{r}/users/"):
            uid = path.rsplit("/", 1)[1]
            self.users[uid].update(json.loads(request.content))
            self.writes.append(("PUT", path))
            return httpx.Response(204)
        return httpx.Response(500, json={"unexpected": path})


async def _run(fake):
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as http:
        return await realm_cleanup.cleanup(http, BASE, "keyconnect", "bootstrap-admin", "pw")


async def test_upgrade_deletes_old_roles_and_kc_sync_and_verifies_existing_users():
    fake = FakeAdmin(registration=False)
    report = await _run(fake)
    assert fake.roles == {"offline_access"}
    assert fake.clients == {"id-web": "kc-web"}
    assert all(u["emailVerified"] for u in fake.users.values() if u.get("email"))
    assert fake.users["u-noemail"]["emailVerified"] is False  # no email: nothing to verify
    assert report == {"roles_deleted": 2, "clients_deleted": 1, "users_verified": 60}


async def test_second_run_changes_nothing_and_never_verifies_sign_ups():
    fake = FakeAdmin(registration=True)  # realm-sync already turned registration on
    fake.roles = {"offline_access"}
    fake.clients = {"id-web": "kc-web"}
    report = await _run(fake)
    assert report == {"roles_deleted": 0, "clients_deleted": 0, "users_verified": 0}
    assert not [w for w in fake.writes if w[0] == "PUT"]
    assert sum(not u["emailVerified"] for u in fake.users.values()) == 61


def test_job_needs_its_settings(monkeypatch, capsys):
    from keyconnect_api import jobs

    for k in ("KEYCLOAK_URL", "KEYCLOAK_USER", "KEYCLOAK_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    assert jobs.main(["realm-cleanup"]) == 1
    assert "KEYCLOAK_URL" in capsys.readouterr().err
