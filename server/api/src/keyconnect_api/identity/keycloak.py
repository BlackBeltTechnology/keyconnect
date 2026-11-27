"""Keycloak admin API client for the membership sync (service account `kc-sync`, read-only roles).

Reads only: groups (with the `keyconnect.sharing` attribute), users, a user's groups and effective realm
roles. KeyConnect never writes people or groups (litellm-admin: managed only in Keycloak).
"""

import time
from dataclasses import dataclass, field
from typing import Any

import httpx

ADMIN_ROLE = "keyconnect-admin"
HOME_GROUP_ATTR = "keyconnect.homeGroup"  # user attribute: the home group path of a user in several groups


class KeycloakUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class GroupSnap:
    id: str
    name: str
    path: str
    parent_id: str | None
    sharing_raw: str | None = None


@dataclass(frozen=True)
class UserSnap:
    id: str
    username: str
    email: str | None
    display_name: str
    enabled: bool
    is_admin: bool
    group_paths: dict[str, str] = field(default_factory=dict)  # direct group id -> path
    home_group: str | None = None  # `keyconnect.homeGroup`, e.g. "/platform"


class KeycloakAdmin:
    def __init__(
        self, base_url: str, realm: str, client_id: str, client_secret: str, http: httpx.AsyncClient | None = None
    ):
        self._http = http or httpx.AsyncClient(timeout=15)
        self._base = base_url.rstrip("/")
        self._realm = realm
        self._client = (client_id, client_secret)
        self._token: tuple[str, float] | None = None

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _bearer(self) -> str:
        if self._token and self._token[1] > time.monotonic():
            return self._token[0]
        r = await self._http.post(
            f"{self._base}/realms/{self._realm}/protocol/openid-connect/token",
            data={"grant_type": "client_credentials", "client_id": self._client[0], "client_secret": self._client[1]},
        )
        if r.status_code != 200:
            raise KeycloakUnavailable(f"token {r.status_code}")
        body = r.json()
        self._token = (body["access_token"], time.monotonic() + max(10, body.get("expires_in", 60) - 30))
        return self._token[0]

    async def _get(self, path: str, **params: Any) -> Any:
        try:
            r = await self._http.get(
                f"{self._base}/admin/realms/{self._realm}{path}",
                params=params,
                headers={"Authorization": f"Bearer {await self._bearer()}"},
            )
        except httpx.HTTPError as e:
            raise KeycloakUnavailable(str(e)) from e
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise KeycloakUnavailable(f"GET {path}: {r.status_code}")
        return r.json()

    async def _paged(self, path: str, **params: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while True:
            page = await self._get(path, first=len(out), max=100, **params) or []
            out.extend(page)
            if len(page) < 100:
                return out

    async def groups(self) -> list[GroupSnap]:
        """Every group, subgroups included (flat list)."""
        out: list[GroupSnap] = []

        async def walk(items: list[dict[str, Any]], parent: str | None) -> None:
            for g in items:
                raw = (g.get("attributes") or {}).get("keyconnect.sharing")
                out.append(
                    GroupSnap(g["id"], g["name"], g.get("path") or f"/{g['name']}", parent, raw[0] if raw else None)
                )
                children = g.get("subGroups") or []
                if not children and g.get("subGroupCount"):
                    children = await self._paged(f"/groups/{g['id']}/children", briefRepresentation="false")
                await walk(children, g["id"])

        await walk(await self._paged("/groups", briefRepresentation="false"), None)
        return out

    async def user_ids(self) -> list[str]:
        return [u["id"] for u in await self._paged("/users", briefRepresentation="true")]

    async def user(self, user_id: str) -> UserSnap | None:
        """Current state of one user, or None when the user no longer exists."""
        u = await self._get(f"/users/{user_id}")
        if u is None:
            return None
        groups = await self._paged(f"/users/{user_id}/groups", briefRepresentation="true")
        roles = await self._get(f"/users/{user_id}/role-mappings/realm/composite") or []
        name = " ".join(p for p in (u.get("firstName"), u.get("lastName")) if p) or u["username"]
        home = ((u.get("attributes") or {}).get(HOME_GROUP_ATTR) or [""])[0].strip()
        return UserSnap(
            id=u["id"],
            username=u["username"],
            email=u.get("email"),
            display_name=name,
            enabled=bool(u.get("enabled", True)),
            is_admin=any(r.get("name") == ADMIN_ROLE for r in roles),
            group_paths={g["id"]: g.get("path") or f"/{g['name']}" for g in groups},
            home_group=home or None,
        )
