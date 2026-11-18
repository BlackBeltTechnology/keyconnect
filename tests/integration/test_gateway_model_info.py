"""L2 X114 (3.88): decrypted-key exposure. The spike (docs/research/spikes/2.13-branding-and-key-exposure.md) found
that LiteLLM's admin read APIs never return a deployment key in clear; `/model/info` is reachable only behind the
admin gate on `gateway.<domain>`: an admin session with a second factor reaches LiteLLM, a member session or a
virtual key alone is answered by the gate (Caddy forward_auth) and never reaches LiteLLM.
"""

import uuid

import pytest
from kcstack import ROOT
from test_websec_gate import HostBrowser, enrol_totp, make_user, start_gate
from test_websec_litellm_sso import GW, gate_signed_in, kc  # noqa: F401  (fixture)

URL = f"{GW}/model/info"


def _gate_answer(r) -> bool:
    """The gate's own answer: a redirect to its sign-in or a refusal from keyconnect-api."""
    return (r.status_code in (302, 303) and "/api/web/auth/gate/login" in r.headers.get("location", "")) or (
        r.status_code in (401, 403) and r.headers.get("x-keyconnect-api") is not None
    )


@pytest.fixture
def secret_deployment(litellm_admin):
    dep = f"x114-{uuid.uuid4().hex[:6]}"
    params = {"model": f"openai/{dep}", "api_base": "http://fake-provider:9000", "api_key": f"sk-{dep}-secret"}
    litellm_admin["a"].post("/model/new", json={"model_name": dep, "litellm_params": params, "model_info": {"id": dep}})
    yield dep
    litellm_admin["a"].post("/model/delete", json={"id": dep})


def test_x114_model_info_reaches_litellm_only_for_a_2fa_admin(kc, secret_deployment, master_key):  # noqa: F811
    assert (ROOT / "docs/research/spikes/2.13-branding-and-key-exposure.md").exists()
    # (a) admin with a second factor: the gate lets it through and LiteLLM answers (with its own admin key)
    admin, _uid = gate_signed_in(kc)
    r = admin.go("GET", URL, headers={"Authorization": f"Bearer {master_key}"})
    assert r.status_code == 200 and isinstance(r.json().get("data"), list), r.text[:300]
    assert f"sk-{secret_deployment}-secret" not in r.text  # never the decrypted deployment key
    # (b) member with a second factor: the gate refuses a session, /model/info goes to the gate's sign-in
    _uid, name, password = make_user(kc, admin=False)
    member = HostBrowser()
    done = enrol_totp(member, start_gate(member, name, password, URL))
    assert member.go("GET", done.headers["location"]).status_code == 403
    assert _gate_answer(member.go("GET", URL))
    # (c) a key alone (even LiteLLM's master key) never passes the gate
    assert _gate_answer(HostBrowser().go("GET", URL, headers={"Authorization": f"Bearer {master_key}"}))
