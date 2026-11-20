"""L2: KeyConnect model group guard on the real LiteLLM (litellm-admin), tasks 5.90, 5.91.

Admin-side objects are written with the master key on replica a; the reconcile runs in the api container
(`test_sync_admin.RECONCILE`). A default-on masking guardrail would fail every request on this stack (no
presidio analyzer), so the test removes everything it creates. Run it alone, not next to traffic tests.
"""

import uuid

import httpx
import pytest
from kcstack import LITELLM, wait_until
from test_sync_admin import RECONCILE
from test_sync_keys import _py

MASK = {
    "default_on": True,
    "pii_entities_config": {"EMAIL_ADDRESS": "MASK"},
    # LiteLLM re-initialises a guardrail on PATCH; presidio needs its API bases (never called here)
    "presidio_analyzer_api_base": "http://fake-provider:9000/presidio-analyzer",
    "presidio_anonymizer_api_base": "http://fake-provider:9000/presidio-anonymizer",
}


@pytest.fixture
def ll(master_key) -> httpx.Client:
    return httpx.Client(base_url=LITELLM["a"], headers={"Authorization": f"Bearer {master_key}"}, timeout=30)


def _router(ll) -> dict:
    return ll.get("/router/settings").json()["current_values"]


def _every_replica(ll, check) -> bool:
    """`check(client)` on every running LiteLLM replica: an admin write lands on replica a, the others load it from
    the database a few seconds later, and the reconcile reaches either one (compose DNS `litellm`)."""
    out = []
    for url in LITELLM.values():
        c = httpx.Client(base_url=url, headers=ll.headers, timeout=30)
        try:
            out.append(check(c))
        except httpx.TransportError:
            continue  # replica not in this stack
        finally:
            c.close()
    return bool(out) and all(out)


def _update_router(ll, **values) -> None:
    ll.post("/config/update", json={"router_settings": values}).raise_for_status()


def _guardrail(ll, name: str, mode: str) -> str:
    body = {"guardrail_name": name, "litellm_params": {"guardrail": "presidio", "mode": mode, **MASK}}
    r = ll.post("/guardrails", json={"guardrail": body})
    r.raise_for_status()
    return r.json()["guardrail_id"]


def _guardrails(ll) -> dict[str, dict]:
    return {g["guardrail_id"]: g for g in ll.get("/v2/guardrails/list").json()["guardrails"]}


def _audit_guard() -> int:
    code = """
import asyncio
from sqlalchemy import func, select
from keyconnect_api.db.models import AuditEvent
from keyconnect_api.identity import store
async def main():
    async with store.sessions()() as s:
        q = select(func.count()).where(AuditEvent.action == "reconcile.guard")
        print((await s.execute(q)).scalar())
asyncio.run(main())
"""
    return int(_py(code))


@pytest.fixture
def clean(ll):
    before = _router(ll)
    made: list[str] = []
    yield made
    for gid in made:
        ll.delete(f"/guardrails/{gid}")
    _update_router(ll, model_group_alias=before.get("model_group_alias") or {}, fallbacks=before.get("fallbacks") or [])


def test_admin_owned_alias_fallback_and_mcp_survive_three_reconciles(ll, clean):
    """X148 (5.90): alias `claude-best` -> anthropic/claude-sonnet-4-5, a same-family fallback and an MCP server;
    3 reconciles -> all three unchanged, 0 guard audit rows."""
    tag = uuid.uuid4().hex[:6]
    alias = {f"claude-best-{tag}": "anthropic/claude-sonnet-4-5"}
    fallback = {f"anthropic/claude-sonnet-4-5-{tag}": ["anthropic/claude-haiku-4-5"]}
    _update_router(
        ll,
        model_group_alias={**(_router(ll).get("model_group_alias") or {}), **alias},
        fallbacks=[*(_router(ll).get("fallbacks") or []), fallback],
    )
    mcp = ll.post(
        "/v1/mcp/server",
        json={"server_name": f"kc_guard_{tag}", "url": "http://fake-provider:9000/mcp", "transport": "http"},
    )
    assert mcp.status_code < 300, mcp.text
    mcp_id = mcp.json()["server_id"]
    try:
        audit0 = _audit_guard()
        for _ in range(3):
            _py(RECONCILE)
        rs = _router(ll)
        assert alias.items() <= (rs.get("model_group_alias") or {}).items()
        assert fallback in (rs.get("fallbacks") or [])
        assert ll.get(f"/v1/mcp/server/{mcp_id}").status_code == 200
        assert _audit_guard() == audit0
    finally:
        ll.delete(f"/v1/mcp/server/{mcp_id}")


def test_masking_guardrail_and_cross_family_alias_disabled(ll, clean):
    """X149 (5.91): PII-mask guardrail and alias `anthropic/best` -> openai/gpt-4.1 disabled, each audited and
    alerted; the logging-only guardrail is untouched."""
    tag = uuid.uuid4().hex[:6]
    cross = f"anthropic/best-{tag}"
    _update_router(ll, model_group_alias={**(_router(ll).get("model_group_alias") or {}), cross: "openai/gpt-4.1"})
    clean.append(log_only := _guardrail(ll, f"kc-log-{tag}", "logging_only"))
    clean.append(masking := _guardrail(ll, f"kc-mask-{tag}", "pre_call"))
    assert wait_until(
        lambda: _every_replica(
            ll, lambda c: cross in (_router(c).get("model_group_alias") or {}) and masking in _guardrails(c)
        ),
        timeout=60,
    )
    audit0 = _audit_guard()
    _py(RECONCILE)
    assert wait_until(
        lambda: _every_replica(ll, lambda c: cross not in (_router(c).get("model_group_alias") or {})), timeout=60
    )
    assert wait_until(lambda: _guardrails(ll)[masking]["litellm_params"]["default_on"] is False, timeout=60)
    g = _guardrails(ll)
    assert g[masking]["litellm_params"]["default_on"] is False
    assert g[log_only]["litellm_params"]["default_on"] is True
    assert _audit_guard() == audit0 + 2
    alerts = _py(
        """
import asyncio
from sqlalchemy import select
from keyconnect_api.db.models import OperatorAlert
from keyconnect_api.identity import store
async def main():
    async with store.sessions()() as s:
        q = select(OperatorAlert.incident).where(OperatorAlert.incident.like("model_group_guard:%"))
        print(" ".join((await s.execute(q)).scalars()))
asyncio.run(main())
"""
    ).split()
    assert f"model_group_guard:alias:{cross}" in alerts and f"model_group_guard:guardrail:{masking}" in alerts
