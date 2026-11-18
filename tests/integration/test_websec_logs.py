"""L2 (E165, task 3.57): no prompt, provider token, member key or master key in any container log, when the
provider answers 400 echoing the request and the token, and when a KeyConnect plugin hook raises with the request
in scope (throwaway LiteLLM, `websec_faults/sitecustomize.py`)."""

import pathlib
import time
import uuid

import httpx
import test_gateway_faults
from kcstack import FAKE_INTERNAL, LITELLM
from test_gateway_faults import faulty  # noqa: F401 (fixture)
from test_websec_stack import logs

FAULTS = pathlib.Path(__file__).parent / "websec_faults"


def chat(base: str, key: str, model: str, marker: str) -> httpx.Response:
    return httpx.post(
        f"{base}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": [{"role": "user", "content": f"say {marker}"}]},
        timeout=60,
    )


def test_no_secret_or_content_in_any_log(kc, fake, faulty, master_key, monkeypatch):  # noqa: F811
    since = time.time() - 1
    marker, token = f"MARKER-{uuid.uuid4().hex}", f"sk-ant-oat01-LOGSCAN-{uuid.uuid4().hex}"
    ben = kc.user("ben", "platform")
    aid = kc.account(
        "A",
        kc.id("ana"),
        "platform",
        litellm_params={"model": "openai/{aid}", "api_base": FAKE_INTERNAL, "api_key": token},
    )
    key = kc.key(ben)
    echo = {"error": {"message": f"bad request: say {marker} (Authorization: Bearer {token})", "type": "invalid"}}
    fake.set(aid, status=400, body=echo)
    r = chat(LITELLM["a"], key, kc.model, marker)
    assert r.status_code >= 400 and fake.requests(), r.text
    monkeypatch.setattr(test_gateway_faults, "FAULTS", FAULTS)
    f = faulty("KC_WEBSEC_HOOK_RAISE=1")
    assert f.wait_ready(), f.logs()[-3000:]
    r = chat(f.url, master_key, kc.model, marker)  # the KcWorld key may be blocked by reconcile by now
    assert r.status_code >= 500, r.text
    every = logs(since) + f.logs()
    assert "injected: KeyConnect pre-call hook failure" in f.logs()  # the fault ran
    leaks = {
        name: [line[:160] for line in every.splitlines() if value in line]
        for name, value in (("marker", marker), ("token", token), ("member key", key), ("master key", master_key))
    }
    assert not any(leaks.values()), {k: (len(v), v[:2]) for k, v in leaks.items() if v}
