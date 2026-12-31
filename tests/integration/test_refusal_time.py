"""L2: a refusal is answered at once (gateway-runtime "Model-conditional queue errors"): LiteLLM's router would wait
out a Retry-After below a minute and ask KeyConnect again, with the client hanging."""

import time

import httpx
import pytest
from kcstack import PROXY

BODIES = {
    "/v1/chat/completions": {"messages": [{"role": "user", "content": "x"}]},
    "/v1/messages": {"max_tokens": 9, "messages": [{"role": "user", "content": "x"}]},
    "/v1/responses": {"input": "x"},
}


@pytest.mark.parametrize("opens_in", [5, 40, 600])
@pytest.mark.parametrize("path", list(BODIES))
def test_no_room_is_answered_at_once(kc, fake, path, opens_in):
    key = kc.key(kc.user("ben", "platform"))
    a = kc.account("A", kc.id("ana"), "platform", used_pct=100.0)
    kc.r.hset(f"kc:win:{a}:5h", "reset_ms", kc.now_ms() + opens_in * 1000)
    t0 = time.monotonic()
    body = {"model": kc.model, **BODIES[path]}
    r = httpx.post(f"{PROXY}{path}", headers={"Authorization": f"Bearer {key}"}, json=body, timeout=100)
    assert r.status_code == 429 and "keyconnect_no_room" in r.text, r.text
    assert time.monotonic() - t0 < 4 and int(r.headers["retry-after"]) <= opens_in
    assert fake.requests() == []
