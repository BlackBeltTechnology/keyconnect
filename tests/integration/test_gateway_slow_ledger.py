"""L2 (quota "Slow ledger counts as unavailable", X231 / 7.66): a throwaway LiteLLM replica (conformance `Replica`)
reaches redis-kc through `fake_provider/delay_proxy.py`, which delays every redis answer. Under the 500 ms command
timeout: routed from the ledger (Priya's gift from Ben, first in her queue, serves); 501 ms: redis-kc counts as
unavailable, degraded mode serves only her own account and Ben's account gets no call. The "under" phase delays by
490 ms, not the scenario's 499: the proxy hop and event-loop scheduling add about 1 ms, so 499 ms of delay is seen
as 500+ ms by the client and times out (recorded under "Spec to amend" in docs/build-log/WP-gateway.md)."""

import subprocess
import time
import uuid

import httpx
import kc_test_containers as kct
import pytest
from kcstack import IMAGE_TAG, PROJECT, ROOT, replica_class, wait_until
from keyconnect_plugin.state import COPY_REFRESH_S

UNDER_MS, OVER_MS = 490, 501
PROXY_SRC = ROOT / "tests/integration/fake_provider/delay_proxy.py"


def _delay(name: str, ms: int) -> None:
    subprocess.run(["docker", "exec", name, "sh", "-c", f"echo {ms} > /tmp/delay_ms"], check=True, timeout=30)
    time.sleep(0.5)  # the proxy re-reads it every 50 ms


@pytest.fixture
def slow_replica():
    name = f"kc-redis-delay-{uuid.uuid4().hex[:6]}"
    run = ["docker", "run", "--rm", "-d", *kct.owned(), "--name", name, "--network", f"{PROJECT}_default"]
    run += ["-v", f"{PROXY_SRC}:/proxy.py:ro", f"keyconnect/api:{IMAGE_TAG}", "python", "/proxy.py"]
    subprocess.run(run, check=True, capture_output=True, timeout=120)
    rep = None
    try:
        rep = replica_class()(env={"KEYCONNECT_REDIS_URL": f"redis://{name}:6379/0"})
        assert wait_until(rep.ready, timeout=400, interval=3), "replica did not start"
        yield rep, name
    finally:
        if rep is not None:
            rep.stop()
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False, timeout=60)


def test_x231_under_500_ms_gated_from_the_ledger_501_ms_own_account_only(kc, fake, slow_replica):
    rep, proxy = slow_replica
    priya, ben = kc.user("priya", "g"), kc.id("ben")
    own = kc.account("P", priya, "g", used_pct=10.0)
    bens = kc.account("B", ben, "g", used_pct=0.0)
    gift = kc.gift("gift", bens, ben, priya)
    qkey = f"kc:queue:{priya}"
    kc.r.delete(qkey)
    kc.r.rpush(qkey, f"gift:{gift}", f"own:{own}", "spare")
    kc._redis_keys.add(qkey)
    key = kc.key(priya)

    def send() -> httpx.Response:
        return httpx.post(
            f"{rep.url}/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": kc.model, "messages": [{"role": "user", "content": uuid.uuid4().hex}]},
            timeout=120,
        )

    assert wait_until(lambda: send().status_code == 200, timeout=120, interval=3)  # deployments loaded, copy started
    # The replica's in-memory copy (degraded mode) has Priya and her account only after a refresh that started
    # after they were written: on a stack with `kc:mirror:ready` the copy refreshes every COPY_REFRESH_S (30 s).
    time.sleep(COPY_REFRESH_S + 3)
    _delay(proxy, UNDER_MS)
    fake.reset()
    r = send()
    assert r.status_code == 200, r.text
    assert [q["body"]["model"] for q in fake.requests()] == [bens]  # the gift served: routed from redis-kc
    _delay(proxy, OVER_MS)
    fake.reset()
    r = send()
    assert r.status_code == 200, (r.text, rep.logs(time.time() - 60)[-4000:])
    assert [q["body"]["model"] for q in fake.requests()] == [own]  # degraded: her own account, 0 calls on Ben's
    assert "redis-kc unavailable" in rep.logs(time.time() - 60)
