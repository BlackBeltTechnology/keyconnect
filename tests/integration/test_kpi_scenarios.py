# ruff: noqa: F811  (fixtures imported from other modules are shadowed by parameters)
"""L2 (WP-kpi): KPI scenarios on the running stack. Each test signs in fresh Keycloak users in a fresh group and
reads the KPI API through Caddy; rows come from real gateway requests (kc world mapped onto the Keycloak ids) or
are seeded in `request_events` / `accounts` with psql.

Tasks 9.4 (90-day retention), 9.17 (performance per model), 9.18 (cooldowns in scope), 9.19 (both attempts fail:
one error, no failover), 9.20 (stream fails after 3 chunks), 9.24 (Accounts scope me), 9.25 (People scope all,
group filter), 9.26 (spare use: used from others, window split "group"), 9.29 (empty results), 9.46 (killed
between insert and ack: no duplicate), 9.47 (KeyConnect Postgres down: rows arrive after, none dropped), 9.37
(new-family model costed at the top price of any family, flagged estimate).
"""

import json
import os
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import kcmembership as members
import pytest
import redis
from kcfixtures import KcWorld
from kcstack import COMPOSE, FAKE_INTERNAL, LITELLM, REDIS_KC_PORT, ROOT, wait_until
from keyconnect_plugin.events import CONSUMER_GROUP, REQUEST_STREAM, Dialect, RequestEvent, Source, StatusClass
from test_kpi_stream import sql
from test_web_session import fresh_admin, make_user, signed_in  # noqa: F401 (fixture)

URL = LITELLM["a"]


def psql(query: str, db: str) -> None:
    subprocess.run(
        [*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", db, "-tAc", query],
        check=True,
        capture_output=True,
        cwd=ROOT,
    )


def compose(*args: str) -> None:
    subprocess.run([*COMPOSE, *args], check=True, capture_output=True, cwd=ROOT)


def api_healthy() -> bool:
    try:
        port = os.environ.get("KC_PORT_API", "18000")
        return httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.fixture
def new_group(stack):
    def make(label: str = "kpi") -> str:
        return members.group(f"{label}-{uuid.uuid4().hex[:6]}")

    return make


def pg_user(uid: str, gid: str | None, name: str) -> None:
    """A membership record straight in the tables (no effects): user, and the home group when given."""
    if gid:
        sql(f"insert into groups (id, name) values ('{gid}', '{gid}') on conflict (id) do nothing")
    sql(
        "insert into users (id, username, display_name, status, notification_prefs)"
        f" values ('{uid}', '{uid}', '{name}', 'active', '{{}}') on conflict (id) do nothing"
    )
    if gid:
        sql(
            f"insert into memberships (user_id, group_id, kind) values ('{uid}', '{gid}', 'home')"
            " on conflict (user_id, group_id) do nothing"
        )


def pg_account(owner: str, gid: str, label: str, aid: str | None = None, models: list[str] | None = None) -> str:
    aid = aid or str(uuid.uuid4())
    sql(
        "insert into accounts (id, owner_id, group_id, provider_id, provider_version, family, plan, label,"
        " provider_account_id, status, admin_disabled, admin_removed, deployment_id, models, sharing_enabled,"
        f" leftovers_enabled) values ('{aid}', '{owner}', '{gid}', 'claude-pro', 1, 'anthropic',"
        f" 'subscription_window', '{label}', '{aid}@test.invalid', 'active', false, false, 'dep-{aid}',"
        f" '{json.dumps(models or [])}', true, false)"
    )
    return aid


def seed(
    user_id: str, group_id: str, n: int = 1, minutes_ago: float = 5, request_id: str | None = None, **cols
) -> None:
    """`n` successful rows at now - `minutes_ago`; `cols` override columns (SQL literals via repr)."""
    rid = repr(request_id) if request_id else "'l2-' || md5(random()::text || g)"
    row = {
        "user_id": repr(user_id),
        "group_id": repr(group_id),
        "source": "'own'",
        "model": "'anthropic/claude-sonnet-4-5'",
        "dialect": "'messages'",
        "status_class": "'success'",
        "origin": "'none'",
        "http_status": "200",
        "input_tokens": "100",
        "output_tokens": "10",
        "cache_read_tokens": "0",
        "cost_list_usd": "0.01",
        "cost_estimate": "false",
        "failover": "false",
        "sticky": "false",
        "streamed": "false",
        **{k: repr(v) for k, v in cols.items()},
    }
    sql(
        f"insert into request_events (request_id, ts, {', '.join(row)}) select {rid},"
        f" now() - interval '{minutes_ago * 60} seconds', {', '.join(row.values())} from generate_series(1, {n}) g"
    )


def kpi(b, tab: str, **params) -> dict:
    r = b.get(f"/api/web/kpi/{tab}", params=params)
    assert r.status_code == 200, r.text
    return r.json()


class World(KcWorld):
    """KcWorld whose names map onto real ids (Keycloak users and groups, account uuids)."""

    def __init__(self, admin: httpx.Client, names: dict[str, str]):
        super().__init__(admin)
        self.names = names

    def id(self, name: str) -> str:
        return self.names.get(name) or super().id(name)


@pytest.fixture
def world(litellm_admin):
    made: list[World] = []

    def make(**names: str) -> World:
        w = World(litellm_admin["a"], names)
        made.append(w)
        return w

    yield make
    for w in made:
        w.close()


def chat(key: str, model: str, **kw) -> httpx.Response:
    return httpx.post(
        f"{URL}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": [{"role": "user", "content": "hi"}], **kw},
        timeout=60,
    )


def count(where: str) -> int:
    return int(sql(f"select count(*) from request_events where {where}")[0][0])


# ------------------------------------------------------------------------------------------------ 9.4
def test_retention_job_keeps_89d_and_removes_91d():
    """E336: rows aged 89 d 23 h and 91 d 0 h; run the retention job: 89 d row present, 91 d row absent."""
    tag = uuid.uuid4().hex[:8]
    seed(f"ret-{tag}", "ret", minutes_ago=89 * 1440 + 23 * 60, request_id=f"ret-89-{tag}")
    seed(f"ret-{tag}", "ret", minutes_ago=91 * 1440, request_id=f"ret-91-{tag}")
    r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT)
    r.delete("kc:api:job:kpi-purge")  # the job runs at start once the hourly lock is free
    compose("restart", "keyconnect-api")
    assert wait_until(lambda: count(f"request_id = 'ret-91-{tag}'") == 0, timeout=120)
    assert count(f"request_id = 'ret-89-{tag}'") == 1
    assert wait_until(api_healthy, timeout=120)


# ------------------------------------------------------------------------------------------------ 9.17
def test_performance_24h_models_and_single_request_percentiles(new_group, make_user):
    """E349: M1 30 requests, M2 1, M3 25 h ago; Performance 24h: rows M1 and M2 only; M2 p50 = p95 = its TTFT."""
    gid = new_group()
    ana = make_user(gid)
    b = signed_in(ana)
    seed(ana["id"], gid, 30, model="m/one", ttft_ms=200, latency_ms=900)
    seed(ana["id"], gid, 1, model="m/two", ttft_ms=777, latency_ms=1500)
    seed(ana["id"], gid, 1, minutes_ago=25 * 60, model="m/three", ttft_ms=50, latency_ms=100)
    models = kpi(b, "performance", scope="me", range="24h")["models"]
    assert [m["model"] for m in models] == ["m/one", "m/two"]
    two = models[1]
    assert two["ttft_p50_ms"] == two["ttft_p95_ms"] == 777


# ------------------------------------------------------------------------------------------------ 9.18
def test_cooldowns_count_only_running_cooldowns_of_the_group(new_group, make_user):
    """E350: platform A cooling after 429, B's cooldown ended 1 min ago; data C cooling: scope group -> 1."""
    platform, data = new_group("platform"), new_group("data")
    ana = make_user(platform)
    b = signed_in(ana)
    pg_user(ana["id"], platform, "Ana")
    ben = f"ben-{uuid.uuid4().hex[:6]}"
    pg_user(ben, data, "Ben")
    a, bb = pg_account(ana["id"], platform, "A"), pg_account(ana["id"], platform, "B")
    c = pg_account(ben, data, "C")
    r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT, decode_responses=True)
    now_ms = int(time.time() * 1000) + int(r.get("kc:test:clock_offset_ms") or 0)
    try:
        r.hset(f"kc:cool:{a}", mapping={"until_ms": now_ms + 600_000, "reason": "429"})
        r.hset(f"kc:cool:{bb}", mapping={"until_ms": now_ms - 60_000, "reason": "429"})
        r.hset(f"kc:cool:{c}", mapping={"until_ms": now_ms + 600_000, "reason": "429"})
        assert kpi(b, "reliability", scope="group", range="24h")["accounts_in_cooldown"] == 1
    finally:
        r.delete(f"kc:cool:{a}", f"kc:cool:{bb}", f"kc:cool:{c}")


# ------------------------------------------------------------------------------------------------ 9.19, 9.20
def test_both_attempts_fail_is_one_error_and_no_failover(new_group, make_user, world, fake):
    """E351: retry on; A 503 and B 503: errors +1, successes +0, failover +0."""
    gid = new_group()
    ana = make_user(gid)
    b = signed_in(ana)
    kc = world(ana=ana["id"], platform=gid)
    uid = kc.user("ana", "platform")
    kc.account("A", uid, "platform", used_pct=5.0)
    kc.account("B", uid, "platform", used_pct=20.0)
    fake.set("*", status=503)
    assert chat(kc.key(uid), kc.model).status_code >= 500
    assert wait_until(lambda: count(f"user_id = '{uid}'") == 1, timeout=30)
    rel = kpi(b, "reliability", scope="me", range="1h")
    assert (rel["errors"], rel["success_rate"], rel["failover_count"]) == (1, 0.0, 0)
    assert len(fake.requests()) == 2  # both accounts were tried


def test_stream_failing_after_three_chunks_is_one_error_without_failover(new_group, make_user, world, fake):
    """E352: streaming request, 3 chunks sent, then upstream 500: 1 error, 0 failovers, row failover=false."""
    gid = new_group()
    ana = make_user(gid)
    b = signed_in(ana)
    kc = world(ana=ana["id"], platform=gid)
    uid = kc.user("ana", "platform")
    kc.account("A", uid, "platform", used_pct=5.0)
    kc.account("B", uid, "platform", used_pct=20.0)

    def chunk(text: str) -> dict:
        return {
            "id": "chatcmpl-x",
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": "fake",
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}],
        }

    error = {"error": {"message": "upstream 500", "type": "server_error", "code": 500}}
    fake.set("*", sse=[{"data": chunk(t)} for t in ("one ", "two ", "three ")] + [{"data": error}])
    with httpx.stream(
        "POST",
        f"{URL}/v1/chat/completions",
        headers={"Authorization": f"Bearer {kc.key(uid)}"},
        json={"model": kc.model, "messages": [{"role": "user", "content": "hi"}], "stream": True},
        timeout=60,
    ) as r:
        try:
            body = "".join(r.iter_text())
        except httpx.HTTPError:
            body = ""
    assert "three" in body or body == ""
    assert wait_until(lambda: count(f"user_id = '{uid}'") == 1, timeout=30)
    time.sleep(2)
    assert sql(f"select status_class <> 'success', failover from request_events where user_id = '{uid}'") == [
        ["t", "f"]
    ]
    rel = kpi(b, "reliability", scope="me", range="1h")
    assert (rel["errors"], rel["failover_count"]) == (1, 0)
    assert len(fake.requests()) == 1  # no retry once chunks were sent


# ------------------------------------------------------------------------------------------------ 9.24
def test_accounts_scope_me_lists_only_own_accounts(new_group, make_user, world):
    """E356: Ana owns 1 account and uses a gift on Ben's account: Accounts scope me -> Ana's account only."""
    gid = new_group()
    ana = make_user(gid)
    b = signed_in(ana)
    pg_user(ana["id"], gid, "Ana")
    ben = f"ben-{uuid.uuid4().hex[:6]}"
    pg_user(ben, gid, "Ben")
    mine = pg_account(ana["id"], gid, "Ana Pro")
    bens = pg_account(ben, gid, "Ben Pro")
    kc = world(ana=ana["id"], ben=ben, platform=gid, A=mine, B=bens)
    kc.gift("g", bens, ben, ana["id"])
    accounts = kpi(b, "accounts", scope="me", range="24h")["accounts"]
    assert [a["id"] for a in accounts] == [mine]


# ------------------------------------------------------------------------------------------------ 9.25, 9.29
def test_people_scope_all_and_group_filter(new_group, make_user):
    """E357: admin; platform 3 people, data 2: People scope all -> all 5 listed (with every other group's members,
    zero usage included); filter data -> the 2 rows from data."""
    platform, data = new_group("platform"), new_group("data")
    b = signed_in(make_user(is_admin=True))
    people = {g: [f"p-{uuid.uuid4().hex[:6]}" for _ in range(k)] for g, k in ((platform, 3), (data, 2))}
    for g, ids in people.items():
        for u in ids:
            pg_user(u, g, u)
            seed(u, g, 2)
    every = {p["person"]["user_id"]: p["requests"] for p in kpi(b, "people", scope="all", range="24h")["people"]}
    seeded = people[platform] + people[data]
    assert {u: every.get(u) for u in seeded} == dict.fromkeys(seeded, 2)
    only = kpi(b, "people", scope="all", range="24h", group_id=data)["people"]
    assert sorted(p["person"]["user_id"] for p in only) == sorted(people[data])


def test_empty_results_are_200_with_zero_counts(make_user):
    """E361: admin, no requests (fresh stack): scope all 30d, Reliability and People -> 200, zeros, empty lists."""
    b = signed_in(make_user(is_admin=True))
    sql("delete from request_events")  # this slot's stack only: a fresh stack has none
    rel = kpi(b, "reliability", scope="all", range="30d")
    assert rel["errors"] == 0 and rel["failover_count"] == 0 and rel["success_rate"] is None
    assert rel["errors_over_time"] == []
    assert {p["requests"] for p in kpi(b, "people", scope="all", range="30d")["people"]} <= {0}  # members, zero rows


# ------------------------------------------------------------------------------------------------ 9.26
def test_spare_use_counts_as_used_from_others_and_group_split(new_group, make_user, world, fake):
    """E358: Ana served by group spare on Ben's account (sharing on): scope group -> Ana's request counted as
    used from others; Ben's account window split shows it under "group", not "gifts"."""
    gid = new_group()
    ana, ben = make_user(gid), make_user(gid)
    b = signed_in(ana)
    pg_user(ana["id"], gid, "Ana")
    pg_user(ben["id"], gid, "Ben")
    bens = str(uuid.uuid4())
    kc = world(ana=ana["id"], ben=ben["id"], platform=gid, B=bens)
    uid = kc.user("ana", "platform")
    kc.account(
        "B",
        ben["id"],
        "platform",
        used_pct=20.0,
        litellm_params={
            "model": "openai/{aid}",
            "api_base": FAKE_INTERNAL,
            "api_key": "fake",
            "input_cost_per_token": 0.00001,
            "output_cost_per_token": 0.00002,
        },
    )
    pg_account(ben["id"], gid, "Ben Pro", aid=bens, models=[kc.model])
    assert chat(kc.key(uid), kc.model).status_code == 200
    assert wait_until(lambda: count(f"user_id = '{uid}'") == 1, timeout=30)
    assert sql(f"select source, account_id from request_events where user_id = '{uid}'") == [["spare", bens]]
    people = kpi(b, "people", scope="group", range="1h")["people"]
    assert [(p["person"]["user_id"], p["used_from_others_pct"]) for p in people if p["requests"]] == [(uid, 100.0)]
    acct = {a["id"]: a for a in kpi(b, "accounts", scope="group", range="24h")["accounts"]}[bens]
    win = acct["windows"][0]
    assert win["group_pct"] > 0 and win["gifts_pct"] == 0


# ------------------------------------------------------------------------------------------------ 9.46
def test_killed_between_insert_and_ack_leaves_no_duplicate():
    """X308: keyconnect-api killed after inserting a batch of 500 and before acking; 3,000 events in the stream;
    restart: request_events holds exactly 3,000 rows for the run."""
    tag = uuid.uuid4().hex[:8]
    r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT, decode_responses=True)
    cid = subprocess.run(
        [*COMPOSE, "ps", "-q", "keyconnect-api"], check=True, capture_output=True, text=True, cwd=ROOT
    ).stdout.strip()
    host = subprocess.run(
        ["docker", "inspect", "-f", "{{.Config.Hostname}}", cid], check=True, capture_output=True, text=True
    ).stdout.strip()
    now_ms = int(time.time() * 1000)
    compose("kill", "keyconnect-api")
    try:
        events = [
            RequestEvent(
                request_id=f"x308-{tag}-{i}",
                ts_ms=now_ms,
                user_id=f"x308-{tag}",
                group_id="x308",
                model="m/x",
                dialect=Dialect.CHAT,
                status_class=StatusClass.SUCCESS,
                source=Source.OWN,
            )
            for i in range(3000)
        ]
        pipe = r.pipeline(transaction=False)
        for ev in events:
            pipe.xadd(REQUEST_STREAM, ev.to_fields())
        pipe.execute()
        # the killed replica had read one batch (its pending list) and committed it, but never acked
        got = r.xreadgroup(CONSUMER_GROUP, host, {REQUEST_STREAM: ">"}, count=500)
        batch = [f["request_id"] for _, entries in got for _, f in entries]
        mine = [i for i in batch if i.startswith(f"x308-{tag}-")]
        assert len(mine) == len(batch) == 500, "stream had unread entries from before the test"
        sql(
            "insert into request_events (request_id, ts, user_id, group_id, source, model, dialect, status_class,"
            " origin, http_status, input_tokens, output_tokens, cache_read_tokens, cost_list_usd, cost_estimate,"
            f" failover, sticky, streamed) select x, now(), 'x308-{tag}', 'x308', 'own', 'm/x', 'chat', 'success',"
            " 'none', 200, 0, 0, 0, 0, false, false, false, false"
            f" from unnest(array[{', '.join(repr(i) for i in batch)}]) x"
        )
    finally:
        compose("start", "keyconnect-api")
    assert wait_until(lambda: count(f"user_id = 'x308-{tag}'") >= 3000, timeout=120)
    time.sleep(3)
    assert count(f"user_id = 'x308-{tag}'") == 3000


# ------------------------------------------------------------------------------------------------ 9.47
def test_keyconnect_postgres_down_rows_arrive_after_restart(world, fake):
    """X309: KeyConnect Postgres down while 600 requests succeed; Postgres back: 600 rows, 0 counted as dropped.
    "Down" = the keyconnect database refuses connections (LiteLLM's database in the same container stays up, as
    LiteLLM needs it to authenticate keys); the outage lasts the 600 requests (stream bound is 24 h)."""
    kc = world()
    uid = kc.user("ana", "platform")
    kc.account("A", uid, "platform")
    key = kc.key(uid)
    dropped = int(kc.r.get("kc:stream:requests:dropped") or 0)
    psql("alter database keyconnect with allow_connections false", "postgres")
    psql("select pg_terminate_backend(pid) from pg_stat_activity where datname = 'keyconnect'", "postgres")
    try:
        with ThreadPoolExecutor(20) as pool:
            codes = list(pool.map(lambda _: chat(key, kc.model).status_code, range(600)))
        assert codes.count(200) == 600
        time.sleep(5)  # the consumer keeps retrying meanwhile
    finally:
        psql("alter database keyconnect with allow_connections true", "postgres")
    assert wait_until(lambda: count(f"user_id = '{uid}'") >= 600, timeout=180)
    time.sleep(3)
    assert count(f"user_id = '{uid}'") == 600
    assert int(kc.r.get("kc:stream:requests:dropped") or 0) == dropped


# ------------------------------------------------------------------------------------------------ 9.37
def test_new_family_model_is_costed_at_the_top_price_as_an_estimate(new_group, make_user, world, fake):
    """E3015: a model of a new provider family (no priced model); 1M input tokens: served (200), the row costs the
    highest input price of any family (the scenario's $75) flagged estimate, the cost total includes it."""
    from test_gateway_unknown_price import top_price

    gid = new_group()
    ana = make_user(gid)
    b = signed_in(ana)
    pg_user(ana["id"], gid, "Ana")
    kc = world(ana=ana["id"], platform=gid)
    kc.model = f"newco{kc.tag}/model-1"
    uid = kc.user("ana", "platform")
    aid = kc.account("A", uid, "platform")
    usage = {"prompt_tokens": 1_000_000, "completion_tokens": 0, "total_tokens": 1_000_000}
    answer = {
        "id": "chatcmpl-e3015",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": aid,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": usage,
    }
    fake.set(aid, body=answer)
    assert chat(kc.key(uid), kc.model).status_code == 200
    assert wait_until(lambda: count(f"user_id = '{uid}'") == 1, timeout=30)
    expected = 1_000_000 * top_price("")["in"]
    ((cost, estimate),) = sql(f"select cost_list_usd, cost_estimate from request_events where user_id = '{uid}'")
    assert abs(float(cost) - expected) < 1e-6 and estimate == "t", (cost, estimate, expected)
    body = kpi(b, "cost", scope="me", range="1h")
    assert abs(body["cost_usd"] - expected) < 1e-6, body
    assert [(m["model"], m["estimate"]) for m in body["models"]] == [(kc.model, True)]
