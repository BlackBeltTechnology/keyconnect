"""L2: degraded mode when redis-kc is gone (gateway-runtime "Degraded mode for shared sources", "Error origin
decides cooldowns"; quota "Gate decisions use the shared ledger").

One redis-kc outage for the module: the world is written, replica A loads its 30 s in-memory copy, redis-kc is
stopped, every test sends its requests to replica A, and redis-kc is started again at the end (AOF keeps the data).
"""

import subprocess
import time

import httpx
import pytest
import redis
from kcfixtures import KcWorld
from kcstack import COMPOSE, LITELLM, REDIS_KC_PORT, ROOT, wait_until
from keyconnect_plugin.state import COPY_REFRESH_S

URL = LITELLM["a"]
COOL_S = 900


def responses(key: str, model: str) -> httpx.Response:
    return httpx.post(
        f"{URL}/v1/responses",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "input": "hi"},
        timeout=60,
    )


def compose(*args: str) -> None:
    subprocess.run([*COMPOSE, *args], cwd=ROOT, check=True, capture_output=True, timeout=120)


def litellm_logs(since: float) -> str:
    p = subprocess.run(
        [*COMPOSE, "logs", "--no-log-prefix", "--since", str(int(since)), "litellm"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return p.stdout + p.stderr


@pytest.fixture(scope="module")
def world(master_key):
    admin = httpx.Client(base_url=URL, headers={"Authorization": f"Bearer {master_key}"}, timeout=30)
    kc = KcWorld(admin)
    w = {"kc": kc}
    # 3.17 / 3.71: Ben owns nothing; Ana's shared platform account has room
    w["ben"] = kc.user("ben", "platform")
    w["ana_acct"] = kc.account("ANA", kc.id("ana"), "platform", used_pct=1.0)
    # 3.71: Priya's own account is in cooldown -> Retry-After from it
    w["priya"] = kc.user("priya", "platform")
    w["priya_cool"] = kc.account("PC", w["priya"], "platform", used_pct=1.0)
    # 7.59 / 7.60: Lena owns A (cooled) and B; a gift from Ben's account G; spare everywhere else
    w["lena"] = kc.user("lena", "platform")
    w["lena_a"] = kc.account("LA", w["lena"], "platform", used_pct=1.0)
    w["lena_b"] = kc.account("LB", w["lena"], "platform", used_pct=40.0)
    w["gift_acct"] = kc.account("G", kc.id("bengift"), "platform", used_pct=0.0)
    kc.gift("gift", w["gift_acct"], kc.id("bengift"), w["lena"])
    # 3.75: Omar's only account is in cooldown
    w["omar"] = kc.user("omar", "platform")
    w["omar_acct"] = kc.account("OM", w["omar"], "platform", used_pct=1.0)
    w["keys"] = {u: kc.key(w[u]) for u in ("ben", "priya", "lena", "omar")}
    w["ghost_key"] = kc.key(kc.id("ghost"))  # 3.24 (b): a user the replica copy does not know
    kc.cool(w["priya_cool"], COOL_S)
    kc.cool(w["omar_acct"], COOL_S)
    # healthy ledger first: Lena routes normally (copy task starts on the first request)
    assert responses(w["keys"]["lena"], kc.model).status_code == 200
    w["lena_a_cooled_ms"] = kc.cool(w["lena_a"], COOL_S)
    time.sleep(COPY_REFRESH_S + 2)  # the copy has seen every key above, cooldowns 31+ s old (7.60)
    w["since"] = time.time()
    compose("stop", "redis-kc")
    try:
        yield w
    finally:
        compose("start", "redis-kc")
        r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT)
        assert wait_until(lambda: _ping(r), timeout=60)
        kc.close()
        admin.close()


def _ping(r) -> bool:
    try:
        return bool(r.ping())
    except redis.RedisError:
        return False


def upstream(fake) -> list[str]:
    return [r["body"]["model"] for r in fake.requests()]


def test_shared_sources_disabled(world, fake):
    # 3.17 (E115): Ben owns no account; Ana's shared account has room in the copy -> 0 calls, gateway origin, log
    kc = world["kc"]
    r = responses(world["keys"]["ben"], kc.model)
    assert r.status_code == 429, r.text
    assert r.headers.get("x-keyconnect-origin") == "gateway"
    assert world["ana_acct"] not in upstream(fake)
    assert "shared sources disabled" in litellm_logs(world["since"])


def test_no_room_retry_after_from_own_accounts(world, fake):
    # 3.71 (E140): no own account can serve, Ana's shared account has room -> 429 no_room, Retry-After from own
    kc = world["kc"]
    r = responses(world["keys"]["priya"], kc.model)
    assert r.status_code == 429, r.text
    assert r.json()["error"]["type"] == "keyconnect_no_room"
    assert r.headers.get("x-keyconnect-origin") == "gateway"
    assert COOL_S - 120 <= int(r.headers["retry-after"]) <= COOL_S
    assert upstream(fake) == []


def test_degraded_serves_own_only_and_skips_copied_cooldown(world, fake):
    # 7.60 (X211): A's cooldown 31+ s before the outage is in the copy -> A skipped, own B serves.
    # 7.59 (X210) first half: own account serves, 0 calls on the gift or spare accounts.
    kc = world["kc"]
    r = responses(world["keys"]["lena"], kc.model)
    assert r.status_code == 200, r.text
    assert upstream(fake) == [world["lena_b"]]


def test_cooldown_in_copy_holds_for_20_trials(world, fake):
    # 3.75 (P111): Omar's cooled account gets 0 calls in 20 degraded requests
    kc = world["kc"]
    codes = [responses(world["keys"]["omar"], kc.model).status_code for _ in range(20)]
    assert codes == [429] * 20
    assert world["omar_acct"] not in upstream(fake)


def test_unknown_caller_without_ledger_is_routing_unavailable(world, fake):
    # 3.24 (E110) (b): 503 keyconnect_routing_unavailable, gateway origin, 0 cooldowns, 0 upstream calls
    kc = world["kc"]
    r = responses(world["ghost_key"], kc.model)
    assert r.status_code == 503, r.text
    assert r.json()["error"]["type"] == "keyconnect_routing_unavailable"
    assert r.headers.get("x-keyconnect-origin") == "gateway"
    assert upstream(fake) == []
