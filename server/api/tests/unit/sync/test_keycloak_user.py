"""L1: `KeycloakAdmin.user` reads the `keyconnect.homeGroup` user attribute (identity "Home group and ask-only
groups")."""

import httpx
from keyconnect_api.identity.keycloak import KeycloakAdmin


def _handler(attributes):
    def handle(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 300})
        if p.endswith("/groups"):
            return httpx.Response(200, json=[{"id": "G1", "name": "platform", "path": "/platform"}])
        if p.endswith("/composite"):
            return httpx.Response(200, json=[])
        body = {"id": "u1", "username": "ana", "enabled": True}
        if attributes is not None:
            body["attributes"] = attributes
        return httpx.Response(200, json=body)

    return handle


async def _user(attributes):
    http = httpx.AsyncClient(transport=httpx.MockTransport(_handler(attributes)))
    kc = KeycloakAdmin("http://kc", "keyconnect", "kc-sync", "s", http=http)
    return await kc.user("u1")


async def test_home_group_attribute_read():
    u = await _user({"keyconnect.homeGroup": ["/platform"]})
    assert u.home_group == "/platform" and u.group_paths == {"G1": "/platform"}


async def test_no_attribute():
    assert (await _user(None)).home_group is None
    assert (await _user({"keyconnect.homeGroup": [" "]})).home_group is None
