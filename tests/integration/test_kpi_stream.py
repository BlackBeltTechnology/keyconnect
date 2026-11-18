"""L2 (WP-kpi): request events reach `request_events` through the redis-kc stream and the keyconnect-api consumer.

Tasks 3.30 (one row per request with retry, one for a dropped stream), 9.5 (sources own/gift/spare), 3.84/9.6
(overflow while keyconnect-api is down: dropped count + one operator alert).
"""

import subprocess
import time

import httpx
import pytest
from kcstack import COMPOSE, LITELLM, ROOT, wait_until

URL = LITELLM["a"]


def sql(query: str) -> list[list[str]]:
    out = subprocess.run(
        [
            *COMPOSE,
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "postgres",
            "-d",
            "keyconnect",
            "-tA",
            "-F",
            "|",
            "-c",
            query,
        ],
        check=True,
        capture_output=True,
        text=True,
        cwd=ROOT,
    ).stdout
    return [line.split("|") for line in out.splitlines() if line]


def rows_of(user: str, cols: str = "request_id") -> list[list[str]]:
    return sql(f"select {cols} from request_events where user_id = '{user}' order by ts")


def chat(key: str, model: str, **kw) -> httpx.Response:
    return httpx.post(
        f"{URL}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": [{"role": "user", "content": "hi"}], **kw},
        timeout=60,
    )


def test_failover_is_one_row_and_dropped_stream_is_one_row(kc, fake):
    ben = kc.user("ben", "platform")
    p = kc.account("P", kc.id("ana"), "platform", used_pct=5.0)
    kc.account("Q", kc.id("kenji"), "platform", used_pct=20.0)
    key = kc.key(ben)
    fake.set(p, status=500, times=1)
    assert chat(key, kc.model).status_code == 200
    assert wait_until(lambda: len(rows_of(ben)) == 1, timeout=20)
    time.sleep(1)
    assert rows_of(ben, "status_class, failover") == [["success", "t"]]

    cara = kc.user("cara", "platform")
    fake.set("*", delay_ms=3000)
    body = {"model": kc.model, "messages": [{"role": "user", "content": "hi"}], "stream": True}
    with pytest.raises(httpx.TimeoutException):  # the client drops the stream before the first chunk
        httpx.post(
            f"{URL}/v1/chat/completions", headers={"Authorization": f"Bearer {kc.key(cara)}"}, json=body, timeout=1
        )
    assert wait_until(lambda: len(rows_of(cara)) == 1, timeout=30)
    time.sleep(2)
    assert len(rows_of(cara)) == 1


@pytest.mark.xfail(
    strict=True,
    reason="WP-gateway: hooks._event never sets RequestEvent.gift_giver_id (the gift's giver), so the gift row "
    "has no giver; sources own/gift/spare and the group already match",
)
def test_sources_own_gift_and_spare(kc, fake):
    """E337 (9.5): Ana served by her own account, by Ben's gift, by group spare: sources own/gift/spare, the
    gift giver only on the gift row, the group on all three."""
    ana, ben, kenji = kc.user("ana", "platform"), kc.user("ben", "platform"), kc.user("kenji", "platform")
    own = kc.account("A", ana, "platform")
    bens = kc.account("B", ben, "platform", sharing="0")
    kc.account("C", kenji, "platform")
    gift = kc.gift("g", bens, ben, ana)
    key = kc.key(ana)
    assert chat(key, kc.model).status_code == 200
    assert wait_until(lambda: len(rows_of(ana)) == 1, timeout=20)
    kc.cool(own, 600)
    assert chat(key, kc.model).status_code == 200
    assert wait_until(lambda: len(rows_of(ana)) == 2, timeout=20)
    kc.r.srem(f"kc:acct:{bens}:gifts", gift)
    kc.r.delete(f"kc:gift:{gift}")
    assert chat(key, kc.model).status_code == 200
    assert wait_until(lambda: len(rows_of(ana)) == 3, timeout=20)
    g = kc.id("platform")
    assert rows_of(ana, "source, gift_giver_id, group_id") == [["own", "", g], ["gift", ben, g], ["spare", "", g]]
    assert [f["body"]["model"] for f in fake.requests()][-3:] == [own, bens, kc.id("C")]


def test_overflow_while_api_down_is_counted_and_alerted(kc, fake):
    # Stream ids are redis-kc real time while the producer's MINID follows the test clock, so the 24 h age-out
    # is simulated by an exact trim between the two events (the bound itself is the producer's, WP-gateway).
    dan = kc.user("dan", "platform")
    kc.account("D", dan, "platform")
    key = kc.key(dan)
    before = int(kc.r.get("kc:stream:requests:dropped") or 0)
    sql("delete from operator_alerts where incident = 'request_events_dropped'")

    def ids() -> list[str]:
        return [i for i, f in kc.r.xrange("kc:stream:requests") if f.get("user_id") == dan]

    subprocess.run([*COMPOSE, "stop", "keyconnect-api"], check=True, capture_output=True, cwd=ROOT)
    try:
        assert chat(key, kc.model).status_code == 200  # ages out unread (24 h 01 m)
        assert wait_until(lambda: len(ids()) == 1, timeout=10, interval=0.1)
        assert chat(key, kc.model).status_code == 200  # still inside the bound (23 h 59 m)
        assert wait_until(lambda: len(ids()) == 2, timeout=10, interval=0.1)
        kept = ids()[1]
        kc.r.xtrim("kc:stream:requests", minid=kept, approximate=False)
    finally:
        subprocess.run([*COMPOSE, "start", "keyconnect-api"], check=True, capture_output=True, cwd=ROOT)
    assert wait_until(lambda: len(rows_of(dan)) == 1, timeout=60)
    assert int(kc.r.get("kc:stream:requests:dropped") or 0) - before == 1  # exactly the aged-out event
    alerts = sql("select detail->>'dropped' from operator_alerts where incident = 'request_events_dropped'")
    assert len(alerts) == 1
    time.sleep(2)
    assert len(rows_of(dan)) == 1
