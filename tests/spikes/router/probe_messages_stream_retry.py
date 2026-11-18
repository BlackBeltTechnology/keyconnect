"""Ad-hoc probe (spike 2.2 side finding): /v1/messages stream to an openai/* deployment, upstream stream unparsable.
Run: eval "$(ops/test-stack.sh env 1)"; uv run python tests/spikes/router/probe_messages_stream_retry.py"""

import sys

import httpx

sys.path.insert(0, "tests/spikes/router")
sys.path.insert(0, "tests/integration")
from kcfixtures import _env
from kcstack import FAKE, LITELLM
from routerlib import Deployments, Spike, uid

mk = _env()["LITELLM_MASTER_KEY"]
adm = {k: httpx.Client(base_url=v, headers={"Authorization": f"Bearer {mk}"}, timeout=30) for k, v in LITELLM.items()}
s = Spike()
s.reset()
d = Deployments(adm)
g = uid("kcmsg")
a = d.add(g, f"{g}-a", upstream=f"openai/{g}", api_key="ka")
s.prefer(a)
httpx.post(FAKE + "/_reset")
with httpx.stream(
    "POST",
    LITELLM["a"] + "/v1/messages",
    headers={"Authorization": f"Bearer {mk}"},
    json={"model": g, "max_tokens": 16, "stream": True, "messages": [{"role": "user", "content": "hi"}]},
    timeout=30,
) as r:
    body = r.read().decode()
print("status", r.status_code, "events:", [ln for ln in body.splitlines() if ln.startswith("event:")])
print("upstream:", [q["path"] for q in httpx.get(FAKE + "/_requests").json()])
print("strategy calls:", [(e["call_id"][:8], e["chosen"][-1]) for e in s.events(model=g)])
d.cleanup()
s.reset()
