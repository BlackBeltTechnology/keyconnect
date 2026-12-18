"""L2: admin model timeouts against the fake provider (gateway-runtime "Admin timeouts applied per request"; design
D28). A first byte later than the route's 120 s `stream_timeout` gets through when the model has a 300 s setting in
redis-kc `kc:cfg:model_settings`. Slow (130 s): runs at the 7.1 gate."""

import json
import time

import httpx
from kcstack import LITELLM

COMPAT_TTL_S = 5


def test_300s_first_byte_setting_lets_a_slow_first_byte_through(kc, fake):
    ana = kc.user("ana-slow", "platform")
    acct = kc.account("SLOW", ana, "platform", used_pct=1.0)
    fake.set(acct, delay_ms=130_000)
    kc.r.set("kc:cfg:model_settings", json.dumps({kc.model: {"stream_timeout": 300, "timeout": 600}}))
    time.sleep(COMPAT_TTL_S + 1)  # the hook re-reads the setting every COMPAT_TTL_S
    try:
        r = httpx.post(
            f"{LITELLM['a']}/v1/chat/completions",
            headers={"Authorization": f"Bearer {kc.key(ana)}"},
            json={"model": kc.model, "stream": True, "messages": [{"role": "user", "content": "hi"}]},
            timeout=240,
        )
        assert r.status_code == 200, r.text
    finally:
        kc.r.delete("kc:cfg:model_settings")
