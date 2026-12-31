"""LiteLLM bumps keep the admin-host write policy complete (group-admins-and-admin-plugin D11, task 6.8): every write
route in LiteLLM's OpenAPI document is classified in `fixtures/litellm-write-routes.json` (KeyConnect-owned = refused by
`gate.refused_write`, a read-as-POST or the admin pause = `gate.WRITE_EXCEPTIONS`, or LiteLLM-owned), and the class
agrees with the gate. An unclassified new route, or a new entry in LiteLLM's workspace switcher, fails the LiteLLM
update pull request. The first tests need no stack; the last two read the slot's LiteLLM."""

import copy
import json
import pathlib
import re

import httpx
import pytest
from keyconnect_api.security import gate

SNAPSHOT = json.loads((pathlib.Path(__file__).parent / "fixtures/litellm-write-routes.json").read_text())
SAFE = {"GET", "HEAD", "OPTIONS", "PARAMETERS"}
SWITCHER = [
    "ai-gateway",
    "customer-portal",
    "chat",
    "conversations",
    "moyai",
    "lens",
]  # LiteLLM 1.116.0's built-in workspaces (plugins come after them)
GW = "gateway.example.com"


class _S:  # gate.refused_write only reads the admin host
    admin_hosts = (GW,)


def problems(openapi: dict) -> list[str]:
    """Write routes not classified, or classified against what the gate does."""
    classes = {r: k for k in ("keyconnect_owned", "read_or_admin_pause", "litellm_owned") for r in SNAPSHOT[k]}
    out = []
    for path, ops in openapi["paths"].items():
        for method in ops:
            m = method.upper()
            if m in SAFE:
                continue
            route = f"{m} {path}"
            k = classes.get(route)
            if k is None:
                out.append(f"unclassified LiteLLM write route: {route}")
                continue
            refused = gate.refused_write(GW, _S, m, path)
            if refused != (k == "keyconnect_owned"):
                out.append(f"{route} is {k} but the gate {'refuses' if refused else 'lets it through'}")
    return out


def _openapi(routes: list[str]) -> dict:
    paths: dict[str, dict] = {}
    for r in routes:
        m, p = r.split(" ", 1)
        paths.setdefault(p, {})[m.lower()] = {}
    return {"paths": paths}


BASELINE = _openapi(SNAPSHOT["keyconnect_owned"] + SNAPSHOT["read_or_admin_pause"] + SNAPSHOT["litellm_owned"])


def test_pinned_litellm_write_routes_are_all_classified():
    assert problems(BASELINE) == []
    assert len(SNAPSHOT["keyconnect_owned"]) >= 60  # the gate list really refuses the KeyConnect-owned routes


def test_a_new_write_route_fails_until_classified():
    doc = copy.deepcopy(BASELINE)
    doc["paths"]["/key/new_thing"] = {"post": {}}
    doc["paths"]["/v1/brand_new"] = {"put": {}}
    assert problems(doc) == [
        "unclassified LiteLLM write route: POST /key/new_thing",
        "unclassified LiteLLM write route: PUT /v1/brand_new",
    ]


def test_a_route_the_gate_stops_refusing_is_reported(monkeypatch):
    monkeypatch.setattr(
        gate,
        "WRITE_EXCEPTIONS",
        re.compile(r"^/(key/health|budget/info|model/update|model/[^/]+/update|key/generate)$"),
    )
    assert "POST /key/generate is keyconnect_owned but the gate lets it through" in problems(BASELINE)


@pytest.fixture
def litellm_a(stack):
    from kcstack import LITELLM

    return LITELLM["a"]


def test_running_litellm_write_routes_are_classified(litellm_a, master_key):
    doc = httpx.get(f"{litellm_a}/openapi.json", headers={"Authorization": f"Bearer {master_key}"}, timeout=30).json()
    assert problems(doc) == []


def test_litellm_workspace_switcher_has_no_new_entry(litellm_a):
    base = f"{litellm_a}/ui/"
    queue = sorted(set(re.findall(r"_next/static/chunks/[\w.-]+\.js", httpx.get(base, timeout=15).text)))
    seen: set[str] = set()
    while queue and len(seen) < 600:
        c = queue.pop(0)
        if c in seen:
            continue
        seen.add(c)
        text = httpx.get(base + c, timeout=15).text
        m = re.search(r'\w="ai-gateway"((?:,\w="[a-z-]+")*)', text)
        if m and m.group(1):
            assert ["ai-gateway", *re.findall(r'"([a-z-]+)"', m.group(1))] == SWITCHER
            return
        queue += [f"_next/{n}" for n in re.findall(r"static/chunks/[\w.-]+\.js", text) if f"_next/{n}" not in seen]
    pytest.fail("LiteLLM's workspace switcher was not found in its UI chunks (design D14, D10b)")
