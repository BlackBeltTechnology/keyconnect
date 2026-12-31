# ruff: noqa: F811  (pytest fixtures imported from the accounts suites are parameters here)
"""L2 (gateway-runtime "Account metadata written only on state change": E114 / 3.16, E1008 / 3.67), on the accounts
overlay (`accounts_compose.yaml`: fake OAuth server, `litellm-fault` proxy recording every LiteLLM admin call).
The hourly allow-list check runs the way the worker runs it (`allowlist.check_due` in the keyconnect-api
container, test clock advanced past the check period), the token refresh with WP-accounts' `_refresh`."""

import pytest
from kcstack import other_api_replicas_paused
from test_accounts_logins import _py, admin, ben, fo, group  # noqa: F401  (fixtures)
from test_accounts_refresh import _claude, _refresh, _state, fault  # noqa: F401  (fixtures)
from test_websec_bff import user  # noqa: F401  (fixture)

CHECK = """
import asyncio
from datetime import timedelta
from sqlalchemy import select
from keyconnect_api.accounts import allowlist, service
from keyconnect_api.db.models import Account
async def main():
    d = service.get()
    await allowlist.check_due(d)
    async with d.sessions() as s:  # checked just now, by this call or by the server's own tick before it
        q = select(Account.id).where(Account.models_checked_at > d.now_dt() - timedelta(minutes=10))
        print(",".join(str(a) for a in (await s.execute(q)).scalars()))
asyncio.run(main())
"""
PERIOD_S = 3600 + 600  # allowlist.EVERY_S + JITTER_S


def _updates(fault, dep: str) -> list[dict]:
    return [
        c
        for c in fault.get("/_fault/calls").json()
        if c["path"] == "/model/update" and ((c["body"] or {}).get("model_info") or {}).get("id") == dep
    ]


@pytest.fixture
def quiet_replicas():
    """Only keyconnect-api runs its background checks: api-b/api-c (with the accounts overlay) would check the same
    account on the same clock advance and write too (each writes once per change; the count is per replica)."""
    with other_api_replicas_paused():
        yield


def test_e114_allow_list_written_once_per_change(ben, fo, fault, clock, quiet_replicas):
    aid = _claude(ben, fo)
    dep = _state(aid)["deployment_id"]
    fo.post(
        "/_control/script",
        json={"kind": "models", "answers": [], "models": ["claude-sonnet-4-5-20250929", "claude-opus-4-1-20250805"]},
    )
    fault.post("/_fault/reset")
    clock.advance(PERIOD_S)
    assert aid in _py(CHECK)  # check N: one model dropped
    (w,) = _updates(fault, dep)
    assert w["status"] == 200 and "kc_models" in w["body"]["model_info"], w
    assert all("haiku" not in m for m in w["body"]["model_info"]["kc_models"]), w
    clock.advance(PERIOD_S)
    assert aid in _py(CHECK)  # check N+1: the provider answers 304 (same ETag)
    assert len(_updates(fault, dep)) == 1


def test_e1008_token_refresh_writes_only_the_token(ben, fo, fault, quiet_replicas):
    aid = _claude(ben, fo)
    dep = _state(aid)["deployment_id"]
    fault.post("/_fault/reset")
    assert _refresh(aid) == "refreshed"
    (w,) = _updates(fault, dep)  # exactly one /model/update for the account's deployment
    assert set(w["body"]["litellm_params"]) == {"api_key"}, w
    assert set(w["body"]["model_info"]) == {"id", "kc_token_expires"}, w  # no other kc_* field
