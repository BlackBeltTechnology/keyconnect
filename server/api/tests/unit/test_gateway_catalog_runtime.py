"""WP-gateway L1: catalog runtime (gateway-runtime: hourly catalog, download validation, first run and operator
override, model map base, served map, reload on every replica). Tasks 3.6, 3.91 and the L1 halves of 3.65,
3.68, 3.90, 3.96. Postgres in Docker (schema at head); skipped without Docker."""

import asyncio
import json
from typing import Any

import httpx
import pytest
from keyconnect_api import outbound
from keyconnect_api.catalog import rules, runtime, served
from keyconnect_api.db import async_url
from keyconnect_api.db.models import CatalogEvent, CatalogVersion, OperatorAlert, ServedMap, Setting
from keyconnect_plugin import servedmap
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

BASE = {"claude-sonnet-4-5": {"litellm_provider": "anthropic", "input_cost_per_token": 3e-06, "mode": "chat"}}


def models_dev(n: int, price: float = 3.0, ctx: int = 200_000, prefix: str = "m") -> dict[str, Any]:
    models = {
        f"{prefix}{i}": {"cost": {"input": price, "output": 15.0}, "limit": {"context": ctx, "output": 8192}}
        for i in range(n)
    }
    return {"anthropic": {"models": {"claude-sonnet-4-5": models.pop(f"{prefix}0"), **models}}}


OPENROUTER = {
    "data": [
        {
            "id": "anthropic/claude-new",
            "context_length": 100_000,
            "pricing": {"prompt": "0.000003", "completion": "0.000015"},
            "architecture": {"input_modalities": ["text", "image"]},
            "supported_parameters": ["reasoning"],
        }
    ]
}


class Upstream:
    """Fake models.dev + OpenRouter behind `fetch(url, policy)`."""

    def __init__(self, md: Any, orr: Any = OPENROUTER):
        self.md, self.orr, self.calls = md, orr, []

    async def __call__(self, url: str, policy: outbound.Policy) -> httpx.Response:
        self.calls.append(url)
        body = self.md if "models.dev" in url else self.orr
        if isinstance(body, Exception):
            raise body
        return httpx.Response(200, content=body if isinstance(body, bytes) else json.dumps(body).encode())


# ---------------------------------------------------------------------------------------------- fixtures


@pytest.fixture
async def sessions(pg_url):
    aengine = create_async_engine(async_url(pg_url))
    yield async_sessionmaker(aengine, expire_on_commit=False)
    await aengine.dispose()


@pytest.fixture
def map_dir(tmp_path):
    src = tmp_path / "bundled.json"
    src.write_text(json.dumps(BASE))
    servedmap.extract(tmp_path / "maps", "sha256-d1", src)
    return tmp_path / "maps"


@pytest.fixture
def config(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("catalog:\n  acceptNext: false\n")
    return p


async def rows(sessions, model) -> list[Any]:
    async with sessions() as s:
        return list((await s.scalars(select(model))).all())


async def live(sessions) -> ServedMap:
    async with sessions() as s:
        return (await s.scalars(select(ServedMap).where(ServedMap.live.is_(True)))).one()


# ---------------------------------------------------------------------------------------------- pure parts


async def test_download_size_cap_through_the_guard():
    """3.65 (L1 half): exactly at the cap accepted, one byte over aborted and rejected."""
    body = json.dumps(models_dev(3)).encode()
    pol = outbound.Policy(frozenset({"models.dev"}), max_bytes=len(body))

    async def resolve(host: str) -> list[str]:
        return ["93.184.216.34"]

    def fetch_with(content: bytes):
        t = httpx.MockTransport(lambda req: httpx.Response(200, content=content))
        return lambda url, policy: outbound.fetch(url, policy, resolver=resolve, transport=t)

    _, entries = await runtime.download(runtime.MODELS_DEV_URL, pol, rules.normalise, fetch_with(body))
    assert len(entries) == 3
    with pytest.raises(runtime.Rejected, match="over"):
        await runtime.download(runtime.MODELS_DEV_URL, pol, rules.normalise, fetch_with(body + b" "))


@pytest.mark.parametrize("delay,ok", [(0.58, True), (0.62, False)])
async def test_download_time_limit(delay, ok):
    """3.91: finishing at 29 s accepted, at 31 s aborted (scaled 1:50 against a 0.60 s limit)."""
    pol = outbound.Policy(frozenset({"models.dev"}), max_bytes=10_000_000, timeout_s=0.60)
    body = json.dumps(models_dev(2)).encode()

    class Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            await asyncio.sleep(delay)
            return httpx.Response(200, content=body)

    async def resolve(host: str) -> list[str]:
        return ["93.184.216.34"]

    fetch = lambda url, policy: outbound.fetch(url, policy, resolver=resolve, transport=Slow())  # noqa: E731
    if ok:
        assert len((await runtime.download(runtime.MODELS_DEV_URL, pol, rules.normalise, fetch))[1]) == 2
    else:
        with pytest.raises(runtime.Rejected, match="timeout"):
            await runtime.download(runtime.MODELS_DEV_URL, pol, rules.normalise, fetch)


@pytest.mark.parametrize("body,why", [(b"{not json", "JSONDecodeError"), (b'{"x": 1}', "Invalid")])
async def test_download_rejects_bad_json_and_schema(body, why):
    with pytest.raises(runtime.Rejected, match=why):
        await runtime.download(runtime.MODELS_DEV_URL, runtime.MD_POLICY, rules.normalise, Upstream(body))


def test_build_adds_the_sentinel_and_is_deterministic():
    primary = rules.normalise(models_dev(2))
    p1, v1, _ = runtime.build(BASE, primary, {})
    p2, v2, _ = runtime.build(BASE, primary, {})
    assert v1 == v2 and servedmap.version_of(p1) == v1 and p1 == p2
    _, v3, _ = runtime.build(BASE, rules.normalise(models_dev(2, price=4.0)), {})
    assert v3 != v1


def test_openrouter_rows_become_entries():
    e = rules.normalise_openrouter(OPENROUTER)["anthropic/claude-new"]
    assert (e.input, e.output, e.context, e.reasoning, e.inputs) == (3.0, 15.0, 100_000, True, ("text", "image"))
    with pytest.raises(rules.Invalid):
        rules.normalise_openrouter({"data": [{"id": "nope"}]})


def test_accept_next_flag(tmp_path):
    p = tmp_path / "c.yaml"
    assert runtime.accept_next_flag(p) is None  # no file here: another server may have it
    p.write_text("catalog: {}\n")
    assert runtime.accept_next_flag(p) is False
    p.write_text("catalog:\n  acceptNext: true\n")
    assert runtime.accept_next_flag(p) is True


# ---------------------------------------------------------------------------------------------- with Postgres


async def test_first_run_rejected_serves_base_with_sentinel_and_alerts(sessions, map_dir, config):
    """3.68: no accepted copy, 999 models -> rejected, base map + sentinel served, alert; 1000 -> baseline."""
    v0 = await runtime.ensure_live(sessions, map_dir)
    assert served.version() == v0 and served.lookup("claude-sonnet-4-5")["input_cost_per_token"] == 3e-06
    assert await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(999))) is None
    assert (await live(sessions)).kc_map_version == v0
    [alert] = await rows(sessions, OperatorAlert)
    assert alert.incident == "catalog_stale" and alert.resolved_at is None
    [cv] = await rows(sessions, CatalogVersion)
    assert not cv.accepted and "999" in cv.reject_reason

    v1 = await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(1000)))
    assert v1 and v1 != v0 and (await live(sessions)).kc_map_version == v1
    assert (await rows(sessions, OperatorAlert))[0].resolved_at is not None
    assert await runtime.sync_live(sessions) == v1
    assert served.lookup("anthropic/m1")["max_input_tokens"] == 200_000
    assert served.lookup("anthropic/claude-new")["supports_vision"] is True  # OpenRouter gap filler


async def test_invalid_download_keeps_last_good_copy(sessions, map_dir, config):
    v1 = await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(1000)))
    for bad in (b"{not json", outbound.OutboundFailed("models.dev: body over 50000000 bytes")):
        assert await runtime.run_once(sessions, map_dir, config, Upstream(bad)) is None
        assert (await live(sessions)).kc_map_version == v1
    assert not (await rows(sessions, OperatorAlert))  # a good copy exists: logged, not alerted


async def test_mass_disappearance_rejected(sessions, map_dir, config):
    await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(1000)))
    assert await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(880))) is None
    assert "12.0% of models gone" in (await rows(sessions, CatalogVersion))[-1].reject_reason


async def test_accept_next_used_once_and_logged(sessions, map_dir, config, caplog):
    """Operator accepts a large change: 30% of prices change -> accepted once; later downloads normal."""
    await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(1000)))
    config.write_text("catalog:\n  acceptNext: true\n")
    changed = models_dev(1000)
    for i, m in enumerate(changed["anthropic"]["models"].values()):
        if i < 300:
            m["cost"]["input"] = 3.3
    assert await runtime.run_once(sessions, map_dir, config, Upstream(changed))
    assert "acceptNext used once" in caplog.text
    assert [s.key for s in await rows(sessions, Setting)] == [runtime.ACCEPT_NEXT_USED]
    assert await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(1000))) is None  # flag spent
    config.write_text("catalog:\n  acceptNext: false\n")
    await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(1000)))
    assert not await rows(sessions, Setting)


async def test_accept_next_stays_spent_on_a_server_without_the_file(sessions, map_dir, config, tmp_path):
    """A keyconnect-api without the config folder must not give the flag back to the one that has it."""
    await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(1000)))
    config.write_text("catalog:\n  acceptNext: true\n")
    assert await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(800)))  # spends the flag
    await runtime.run_once(sessions, map_dir, tmp_path / "none.yaml", Upstream(models_dev(800)))
    assert await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(600))) is None


async def test_big_change_and_unchanged_download(sessions, map_dir, config):
    await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(1000)))
    big = models_dev(1000)
    big["anthropic"]["models"]["m1"]["cost"]["input"] = 9.0  # +200%, one model only
    assert await runtime.run_once(sessions, map_dir, config, Upstream(big))
    assert any(e.kind == "big_change" and e.model_id == "anthropic/m1" for e in await rows(sessions, CatalogEvent))
    assert await runtime.run_once(sessions, map_dir, config, Upstream(big)) is None  # same map: no new version


async def test_new_litellm_digest_rebuilds_on_its_base(sessions, map_dir, config, tmp_path):
    v1 = await runtime.run_once(sessions, map_dir, config, Upstream(models_dev(1000)))
    src = tmp_path / "d2.json"
    src.write_text(json.dumps({**BASE, "gpt-x": {"litellm_provider": "openai", "mode": "chat"}}))
    servedmap.extract(map_dir, "sha256-d2", src)
    v2 = await runtime.ensure_live(sessions, map_dir)
    assert v2 != v1 and (await live(sessions)).litellm_digest == "sha256-d2" and served.lookup("gpt-x")


# ---------------------------------------------------------------------------------------------- replicas


class Replicas:
    """Fake LiteLLM replicas: `fail[ip]` = number of reloads answering 500 (-1 = always)."""

    def __init__(self, version: dict[str, str], fail: dict[str, int] | None = None):
        self.version, self.fail, self.reloads = version, fail or {}, []
        self.down: set[str] = set()

    def transport(self, target: str) -> httpx.MockTransport:
        def h(req: httpx.Request) -> httpx.Response:
            ip = req.url.host
            if ip in self.down:
                raise httpx.ConnectError("connection refused", request=req)
            if req.url.path == "/public/litellm_model_cost_map":
                return httpx.Response(200, json={servedmap.KEY: servedmap.sentinel(self.version[ip])})
            assert req.headers["authorization"] == "Bearer mk"
            self.reloads.append(ip)
            if self.fail.get(ip, 0):
                self.fail[ip] -= 1
                return httpx.Response(500)
            self.version[ip] = target
            return httpx.Response(200)

        return httpx.MockTransport(h)


async def _reload(reps: Replicas, sessions=None):
    sleeps: list[float] = []

    async def sleep(s: float) -> None:
        sleeps.append(s)

    async def resolve(host: str) -> list[str]:
        assert host == "litellm"
        return sorted(reps.version)

    kw = dict(host="litellm", port=4000, master_key="mk", resolve=resolve, transport=reps.transport("v7"), sleep=sleep)
    lag = await (runtime.reconcile(sessions, "v7", **kw) if sessions else runtime.reload_replicas("v7", **kw))
    return lag, sleeps


async def test_reload_reaches_every_replica():
    reps = Replicas({"10.0.0.1": "v6", "10.0.0.2": "v6", "10.0.0.3": "v7"})
    lag, sleeps = await _reload(reps)
    assert lag == [] and set(reps.version.values()) == {"v7"}
    assert reps.reloads == ["10.0.0.1", "10.0.0.2"] and sleeps == []  # replica 3 already on v7


async def test_replica_failing_once_is_retried():
    """3.90 (L1 half): replica 2 answers the reload with 500 once -> retried, both on the new version."""
    reps = Replicas({"10.0.0.1": "v6", "10.0.0.2": "v6"}, fail={"10.0.0.2": 1})
    lag, sleeps = await _reload(reps)
    assert lag == [] and set(reps.version.values()) == {"v7"} and sleeps == [10.0]


async def test_replica_never_updating_is_alerted_and_retried_next_reconcile(sessions):
    """3.96 (L1 half): 500 every time -> 3 retries 10 s apart, reconcile_drift alert; next reconcile retries."""
    reps = Replicas({"10.0.0.1": "v6", "10.0.0.2": "v6"}, fail={"10.0.0.2": -1})
    lag, sleeps = await _reload(reps, sessions)
    assert lag == ["10.0.0.2"] and sleeps == [10.0, 10.0, 10.0] and reps.reloads.count("10.0.0.2") == 4
    [a] = await rows(sessions, OperatorAlert)
    assert a.incident == "reconcile_drift" and a.detail["replicas"] == ["10.0.0.2"]
    reps.fail["10.0.0.2"] = 0
    lag, _ = await _reload(reps, sessions)
    assert lag == [] and (await rows(sessions, OperatorAlert))[0].resolved_at is not None


async def test_replica_not_running_is_skipped_not_alerted(sessions):
    """A stopped or still-booting replica loads the live map at boot; no retries, no drift alert."""
    reps = Replicas({"10.0.0.1": "v6", "10.0.0.2": "v6"})
    reps.down.add("10.0.0.2")
    lag, sleeps = await _reload(reps, sessions)
    assert lag == [] and sleeps == [] and reps.version["10.0.0.1"] == "v7"
    assert not await rows(sessions, OperatorAlert)


async def test_replica_booting_during_the_reload_is_reloaded_once_up(sessions):
    """A replica that loaded the old map while booting and was not yet listening when the new map went live (CI
    run 45614645718: models.dev map on the api, LiteLLM's base map on both replicas for an hour) is re-checked every
    15 s and reloaded once it answers; no drift alert."""
    reps = Replicas({"10.0.0.1": "v6", "10.0.0.2": "v6"})
    reps.down.add("10.0.0.2")
    sleeps: list[float] = []

    async def sleep(s: float) -> None:
        sleeps.append(s)
        if len(sleeps) == 2:
            reps.down.discard("10.0.0.2")  # booted, still on the map it loaded at boot

    async def resolve(host: str) -> list[str]:
        return sorted(reps.version)

    kw = dict(host="litellm", port=4000, master_key="mk", resolve=resolve, transport=reps.transport("v7"), sleep=sleep)
    lag = await runtime.converge(sessions, "v7", **kw)
    assert lag == [] and set(reps.version.values()) == {"v7"} and sleeps == [15.0, 15.0]
    assert not await rows(sessions, OperatorAlert)


async def test_no_replica_container_yet_is_waited_for(sessions):
    """Fresh stack: LiteLLM starts after the api is healthy, so the first run finds no `litellm` name (gaierror;
    staging slot 1: `catalog run failed`, next try an hour later). converge waits and reloads it once it answers."""
    import socket

    reps = Replicas({"10.0.0.1": "v6"})
    sleeps: list[float] = []

    async def sleep(s: float) -> None:
        sleeps.append(s)

    async def resolve(host: str) -> list[str]:
        if len(sleeps) < 2:
            raise socket.gaierror(-2, "Name or service not known")
        return sorted(reps.version)

    kw = dict(host="litellm", port=4000, master_key="mk", resolve=resolve, transport=reps.transport("v7"), sleep=sleep)
    assert await runtime.converge(sessions, "v7", **kw) == []
    assert reps.version == {"10.0.0.1": "v7"} and sleeps == [15.0, 15.0]
    assert not await rows(sessions, OperatorAlert)


async def test_replica_down_for_good_is_given_up_after_the_boot_window(sessions):
    reps = Replicas({"10.0.0.1": "v6", "10.0.0.2": "v6"})
    reps.down.add("10.0.0.2")
    sleeps: list[float] = []

    async def sleep(s: float) -> None:
        sleeps.append(s)

    async def resolve(host: str) -> list[str]:
        return sorted(reps.version)

    kw = dict(host="litellm", port=4000, master_key="mk", resolve=resolve, transport=reps.transport("v7"), sleep=sleep)
    assert await runtime.converge(sessions, "v7", **kw) == []
    assert sum(sleeps) == runtime.BOOT_WINDOW_S and reps.version["10.0.0.1"] == "v7"
    assert not await rows(sessions, OperatorAlert)


def test_backend_aliases_come_from_the_provider_definitions():
    # deployments whose LiteLLM backend differs from the model prefix (definitions' `litellmModel` / provider)
    a = runtime.backend_aliases()
    assert ("anthropic", {"supports_reasoning": True}) in a["zai"]
    assert ("openai", {"supports_reasoning": True}) in a["moonshotai"]
    assert "anthropic" not in a  # Claude: native
    payload, _, _ = runtime.build({}, {"zai/glm-4.6": rules.Entry(input=0.6, output=2.2)}, {})
    assert payload["anthropic/glm-4.6"]["supports_reasoning"] is True


# ---------------------------------------------------------------------------------------------- generated providers


def test_provider_meta_keeps_name_env_and_api():
    raw = {"groq": {"name": "Groq", "env": ["GROQ_API_KEY"], "api": "https://api.groq.com/openai/v1", "models": {}}}
    assert rules.provider_meta(raw) == {
        "groq": {"name": "Groq", "env": ["GROQ_API_KEY"], "api": "https://api.groq.com/openai/v1", "doc": None}
    }
    assert rules.provider_meta({"x": "bad"}) == {}


async def test_download_stores_provider_meta_and_regenerates_definitions(sessions, map_dir, config):
    """Each accepted models.dev download keeps its provider metadata; startup and every run regenerate the
    definitions from LiteLLM's provider list (`providers.json` of the running digest) joined with it."""
    from pathlib import Path

    from keyconnect_api.accounts import definitions

    assert runtime.load_providers(map_dir) is None
    assert await runtime.refresh_generated(sessions, map_dir) == 0  # no provider list yet: nothing changes
    snap = Path(__file__).parent / "accounts" / "fixtures" / "litellm_providers.json"
    (map_dir / "sha256-d1" / "providers.json").write_text(snap.read_text())
    md = models_dev(1000)
    md["groq"] = {"name": "GroqCloud", "env": ["GROQ_API_KEY"], "models": {}}
    await runtime.run_once(sessions, map_dir, config, Upstream(md))
    meta = [r for r in await rows(sessions, CatalogVersion) if r.source == runtime.MD_PROVIDERS]
    assert len(meta) == 1 and meta[0].accepted and meta[0].payload["groq"]["name"] == "GroqCloud"
    assert await runtime.refresh_generated(sessions, map_dir) == 117
    assert await runtime.refresh_generated(sessions, map_dir) == 0  # unchanged: no new version
    async with sessions() as s:
        groq = await definitions.active(s, "groq")
    assert groq is not None and groq.generated and groq.name == "GroqCloud"
