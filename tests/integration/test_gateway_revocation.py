"""L2: revocation reaches every LiteLLM replica within 60 s (gateway-runtime "Revocation within 60 seconds on every
replica"), also a replica that was frozen while the key was revoked."""

import subprocess
import time

import httpx
from kcstack import COMPOSE, LITELLM, ROOT


def compose(*args: str) -> None:
    subprocess.run([*COMPOSE, *args], cwd=ROOT, check=True, capture_output=True, timeout=180)


def test_replica_paused_around_the_revoke_refuses_within_60s(kc):
    # 3.85 (X110): replica 2 `docker pause`d for 30 s around the revoke; after unpause it answers 401 for that key
    # no later than 60 s after the revoke
    me = kc.user("me", "g")
    kc.account("A", me, "g")
    key = kc.key(me)
    b = httpx.Client(base_url=LITELLM["b"], headers={"Authorization": f"Bearer {key}"}, timeout=10)
    assert b.get("/v1/models").status_code == 200  # cached on replica 2
    try:
        compose("pause", "litellm-b")
        time.sleep(10)
        kc.admin.post("/key/delete", json={"keys": [key]}).raise_for_status()
        revoked = time.monotonic()
        kc._keys.clear()
        time.sleep(20)
    finally:
        compose("unpause", "litellm-b")
    first_401 = None
    while time.monotonic() - revoked < 75:
        t = time.monotonic()
        try:
            if b.get("/v1/models").status_code == 401:
                first_401 = t - revoked
                break
        except httpx.HTTPError:
            pass
        time.sleep(max(0.0, 1.0 - (time.monotonic() - t)))
    assert first_401 is not None and first_401 <= 60, first_401
