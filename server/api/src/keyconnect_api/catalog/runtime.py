"""Catalog runtime (gateway-runtime 3.6, D3): hourly models.dev download, served map, reload on every replica.

- `download`: one guarded fetch (`outbound.fetch`: allowlisted https host, 50,000,000-byte cap, 30 s), JSON
  and schema check; any failure raises `Rejected` (the last good copy stays).
- `run_once`: models.dev -> `rules.validate` (first run, thresholds, `catalog.acceptNext` used once) ->
  `rules.apply_bounds` -> OpenRouter gap filler -> `rules.merge` on the digest's base map -> a new live
  `served_maps` row with the `kc_map_version` sentinel. Every download is a `catalog_versions` row.
- `ensure_live`: at startup a map for the current LiteLLM digest is live (the last accepted copy on the new
  base, else the bare base map, so LiteLLM boots before the first accepted download).
- `reconcile`: every LiteLLM replica (compose DNS) reports the live `kc_map_version`; a lagging replica is
  reloaded (`/reload/model_cost_map`), retried 3 times 10 s apart, then `reconcile_drift` is alerted. A replica
  refusing connections is skipped (no alert).
- `converge`: `reconcile`, then every 15 s again while a replica refused connections (or no replica name
  resolves yet), up to 10 min: a replica
  still booting may already have loaded the previous map (it fetches at boot, listens later).
- `start`/`stop`: the `catalog` service (MAP_VERSION listener on every replica; the hourly job under a
  redis-kc lock, one replica at a time).
"""

import asyncio
import contextlib
import dataclasses
import functools
import hashlib
import json
import logging
import socket
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml
from keyconnect_plugin import servedmap
from keyconnect_plugin.events import Channel
from keyconnect_plugin.ledger import client as ledger_client
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import outbound
from ..accounts import connect_form, definitions
from ..db.models import CatalogEvent, CatalogVersion, OperatorAlert, ServedMap, Setting
from . import rules, served
from .rules import Entry

log = logging.getLogger("keyconnect.catalog")

MODELS_DEV_URL = "https://models.dev/api.json"
OPENROUTER_URL = "https://openrouter.ai/api/v1/models"
MD_POLICY = outbound.Policy(frozenset({"models.dev"}), max_bytes=50_000_000, timeout_s=30.0)
OR_POLICY = outbound.Policy(frozenset({"openrouter.ai"}), max_bytes=50_000_000, timeout_s=30.0)
ACCEPT_NEXT_USED = "catalog.accept_next_used"
MD_PROVIDERS = "md-providers"  # models.dev provider metadata (name, env, api) of an accepted download
INTERVAL_S = 3600.0
RELOAD_TRIES, RELOAD_GAP_S = 3, 10.0
BOOT_RETRY_S, BOOT_WINDOW_S = 15.0, 600.0  # converge: a replica refusing connections may be booting
LOCK = "kc:lock:catalog"
Fetch = Callable[..., Awaitable[httpx.Response]]
Sessions = async_sessionmaker[AsyncSession]


class Rejected(Exception):
    def __init__(self, reason: str, sha: str = ""):
        super().__init__(reason)
        self.sha = sha


# ---------------------------------------------------------------------------------------------- pure parts


async def download(
    url: str, policy: outbound.Policy, normalise: Callable[[Any], dict[str, Entry]], fetch: Fetch = outbound.fetch
) -> tuple[str, dict[str, Entry]]:
    """(sha256 of the body, entries); raises Rejected (size, time, redirect, address, JSON, schema)."""
    try:
        r = await fetch(url, policy)
    except (outbound.OutboundRefused, outbound.OutboundFailed) as e:
        raise Rejected(str(e)) from e
    sha = hashlib.sha256(r.content).hexdigest()
    if r.status_code != 200:
        raise Rejected(f"HTTP {r.status_code}", sha)
    try:
        return sha, normalise(json.loads(r.content))
    except ValueError as e:  # JSONDecodeError and rules.Invalid
        raise Rejected(f"{type(e).__name__}: {e}", sha) from e


def to_json(entries: dict[str, Entry]) -> dict[str, Any]:
    return {k: dataclasses.asdict(e) for k, e in entries.items()}


def from_json(payload: dict[str, Any] | None) -> dict[str, Entry]:
    return {k: Entry(**{**v, "inputs": tuple(v.get("inputs") or ("text",))}) for k, v in (payload or {}).items()}


@functools.cache
def backend_aliases() -> rules.Aliases:
    """Model prefix -> (LiteLLM backend, capability flags) for each provider definition whose deployment serves
    the prefix's models through another provider's dialect (Z.ai GLM: `zai/*` -> `anthropic/*`)."""
    out: dict[str, tuple[tuple[str, dict[str, bool]], ...]] = {}
    for d in definitions.shipped().values():
        dep = d.deployment
        backend = dep.custom_llm_provider or dep.litellm_model.partition("/")[0]
        if backend != dep.model_prefix and (backend, dep.model_info) not in out.get(dep.model_prefix, ()):
            out[dep.model_prefix] = (*out.get(dep.model_prefix, ()), (backend, dict(dep.model_info)))
    return out


def build(
    base: dict[str, dict[str, Any]], primary: dict[str, Entry], gaps: dict[str, Entry]
) -> tuple[dict[str, Any], str, list[rules.Event]]:
    """(served payload with the sentinel, its version, merge events). Same inputs -> same version."""
    payload, events = rules.merge(base, primary, gaps, backend_aliases())
    payload.pop(servedmap.KEY, None)
    version = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:32]
    payload[servedmap.KEY] = servedmap.sentinel(version)
    return payload, version, events


def load_base(map_dir: str | Path) -> tuple[str, dict[str, Any]]:
    """(digest, base map) written by `model-map-init` for the running LiteLLM image."""
    d = Path(map_dir)
    digest = json.loads((d / "current.json").read_text())["digest"]
    return digest, json.loads((d / digest / "base.json").read_text())


def load_providers(map_dir: str | Path) -> dict[str, Any] | None:
    """LiteLLM's provider list written by `model-map-init` for the running image (None before the first one)."""
    d = Path(map_dir)
    try:
        digest = json.loads((d / "current.json").read_text())["digest"]
        return dict(json.loads((d / digest / "providers.json").read_text()))
    except (OSError, ValueError, KeyError):
        return None


async def refresh_generated(sessions: Sessions, map_dir: str | Path) -> int:
    """Generated provider definitions from LiteLLM's list + the last models.dev provider metadata; returns how many
    changed. Runs at startup and after each catalog download."""
    from ..accounts import allowlist, generated

    snap = load_providers(map_dir)
    if snap is None:
        log.warning("no LiteLLM provider list in %s: generated providers not refreshed", map_dir)
        return 0
    async with sessions() as s, s.begin():
        md = await _last(s, MD_PROVIDERS)
        defs = generated.generate(
            snap, dict(md.payload or {}) if md else {}, definitions.shipped(), allowlist.priced_prefixes() or None
        )
        changed = await definitions.sync_generated(s, defs)
    log.info("generated provider definitions: %d (%d changed)", len(defs), changed)
    return changed


def accept_next_flag(config_file: str | Path) -> bool | None:
    """`catalog.acceptNext: true` in the git-managed config file; None without a file (another server may have it)."""
    try:
        data = yaml.safe_load(Path(config_file).read_text()) or {}
    except FileNotFoundError:
        return None
    return (data.get("catalog") or {}).get("acceptNext") is True


# ---------------------------------------------------------------------------------------------- database


async def _last(s: AsyncSession, source: str) -> CatalogVersion | None:
    q = select(CatalogVersion).where(CatalogVersion.source == source, CatalogVersion.accepted.is_(True))
    return (await s.scalars(q.order_by(CatalogVersion.id.desc()).limit(1))).first()


async def _alert(s: AsyncSession, incident: str, detail: dict[str, Any]) -> None:
    """Open one operator alert per incident (no-op while one is open). WP-websec sends it."""
    stmt = insert(OperatorAlert).values(incident=incident, detail=detail)
    await s.execute(
        stmt.on_conflict_do_nothing(index_elements=["incident"], index_where=OperatorAlert.resolved_at.is_(None))
    )


async def _resolve(s: AsyncSession, incident: str) -> None:
    await s.execute(
        update(OperatorAlert)
        .where(OperatorAlert.incident == incident, OperatorAlert.resolved_at.is_(None))
        .values(resolved_at=datetime.now(UTC))
    )


async def _make_live(s: AsyncSession, digest: str, cv_id: int | None, payload: dict[str, Any], version: str) -> bool:
    """Make `version` the live map; False when it already is."""
    live = (await s.scalars(select(ServedMap.kc_map_version).where(ServedMap.live.is_(True)))).first()
    if live == version:
        return False
    await s.execute(
        insert(ServedMap)
        .values(kc_map_version=version, litellm_digest=digest, catalog_version_id=cv_id, payload=payload)
        .on_conflict_do_nothing(index_elements=["kc_map_version"])
    )
    await s.execute(update(ServedMap).where(ServedMap.live.is_(True)).values(live=False))
    await s.execute(update(ServedMap).where(ServedMap.kc_map_version == version).values(live=True))
    return True


async def _rebuild(
    s: AsyncSession, digest: str, base: dict[str, Any], md: CatalogVersion | None, log_events: bool = False
) -> str | None:
    """Live map = base + last accepted models.dev + last OpenRouter gaps; the new version or None if unchanged."""
    gaps = await _last(s, "openrouter")
    payload, version, events = build(
        base, from_json(md.payload if md else None), from_json(gaps.payload if gaps else None)
    )
    if md is not None and log_events:
        s.add_all(CatalogEvent(catalog_version_id=md.id, **dataclasses.asdict(e)) for e in events)
    return version if await _make_live(s, digest, md.id if md else None, payload, version) else None


async def _openrouter(s: AsyncSession, fetch: Fetch) -> None:
    """Best effort: a failed gap-filler download keeps the last one."""
    try:
        sha, entries = await download(OPENROUTER_URL, OR_POLICY, rules.normalise_openrouter, fetch)
    except Rejected as e:
        log.warning("openrouter download rejected: %s", e)
        s.add(CatalogVersion(source="openrouter", sha256=e.sha, model_count=0, accepted=False, reject_reason=str(e)))
        return
    s.add(
        CatalogVersion(
            source="openrouter", sha256=sha, model_count=len(entries), accepted=True, payload=to_json(entries)
        )
    )
    await s.flush()


async def run_once(
    sessions: Sessions, map_dir: str | Path, config_file: str | Path, fetch: Fetch = outbound.fetch
) -> str | None:
    """One hourly catalog check. Returns the new live `kc_map_version`, or None (rejected or unchanged)."""
    digest, base = load_base(map_dir)
    async with sessions() as s, s.begin():
        last = await _last(s, "models.dev")
        prev = from_json(last.payload) if last else None
        flag = accept_next_flag(config_file)
        used = (await s.get(Setting, ACCEPT_NEXT_USED)) is not None
        if used and flag is False:
            await s.execute(delete(Setting).where(Setting.key == ACCEPT_NEXT_USED))
            used = False
        meta: dict[str, dict[str, Any]] = {}

        def normalise(raw: Any) -> dict[str, Entry]:
            meta.update(rules.provider_meta(raw))
            return rules.normalise(raw)

        try:
            sha, new = await download(MODELS_DEV_URL, MD_POLICY, normalise, fetch)
            verdict = rules.validate(new, prev, accept_next=flag is True and not used)
            if not verdict.accepted:
                raise Rejected(verdict.reason, sha)
        except Rejected as e:
            log.warning("catalog download rejected, last good copy kept: %s", e)
            s.add(
                CatalogVersion(source="models.dev", sha256=e.sha, model_count=0, accepted=False, reject_reason=str(e))
            )
            if last is None:
                await _alert(s, "catalog_stale", {"reason": str(e), "first_run": True})
            return None
        if verdict.used_accept_next:
            log.warning("catalog.acceptNext used once: %s", verdict.reason)
            s.add(Setting(key=ACCEPT_NEXT_USED, value={"sha256": sha}))
        bounded, events = rules.apply_bounds(new, prev or {})
        row = CatalogVersion(
            source="models.dev",
            sha256=sha,
            model_count=len(new),
            accepted=True,
            accept_next_used=verdict.used_accept_next,
            payload=to_json(bounded),
        )
        s.add(row)
        s.add(CatalogVersion(source=MD_PROVIDERS, sha256=sha, model_count=len(meta), accepted=True, payload=meta))
        await s.flush()
        s.add_all(CatalogEvent(catalog_version_id=row.id, **dataclasses.asdict(e)) for e in [*verdict.events, *events])
        await _resolve(s, "catalog_stale")
        log.info("catalog download accepted: %d models (%s)", len(new), verdict.reason or "within thresholds")
        await _openrouter(s, fetch)
        return await _rebuild(s, digest, base, row, log_events=True)


async def ensure_live(sessions: Sessions, map_dir: str | Path) -> str:
    """A live map for the running LiteLLM digest exists and is installed here; returns its version."""
    digest, base = load_base(map_dir)
    async with sessions() as s, s.begin():
        live = (await s.scalars(select(ServedMap).where(ServedMap.live.is_(True)))).first()
        if live is None or live.litellm_digest != digest:
            md = await _last(s, "models.dev")
            await _rebuild(s, digest, base, md)
    return await sync_live(sessions)


async def sync_live(sessions: Sessions) -> str:
    """Install the live map in this process if it is not the installed one."""
    async with sessions() as s:
        version = (await s.scalars(select(ServedMap.kc_map_version).where(ServedMap.live.is_(True)))).first()
        if version and version != served.version():
            served.install((await s.get_one(ServedMap, version)).payload)
    return served.version() or ""


# ---------------------------------------------------------------------------------------------- replicas


async def resolve_all(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({str(i[4][0]) for i in infos})


async def reload_replicas(
    version: str,
    *,
    host: str,
    port: int,
    master_key: str,
    resolve: Callable[[str], Awaitable[list[str]]] = resolve_all,
    transport: httpx.AsyncBaseTransport | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    unreachable: list[str] | None = None,
) -> list[str]:
    """Bring every replica to `version`; returns the replicas that still lag after 3 retries 10 s apart. Replicas
    refusing connections are appended to `unreachable` (when given), not to the result."""
    lagging: list[str] = []
    try:
        ips = await resolve(host)
    except socket.gaierror as e:  # no replica container yet (fresh stack: LiteLLM starts after the api)
        log.info("no replica behind %s yet (%s)", host, e)
        if unreachable is not None:
            unreachable.append(host)
        return lagging
    async with httpx.AsyncClient(transport=transport, timeout=30) as c:
        for ip in ips:
            base = f"http://{ip}:{port}"
            for attempt in range(1 + RELOAD_TRIES):
                try:
                    r = await c.get(f"{base}/public/litellm_model_cost_map")
                    if r.status_code == 200 and servedmap.version_of(r.json()) == version:
                        break
                    r = await c.post(f"{base}/reload/model_cost_map", headers={"Authorization": f"Bearer {master_key}"})
                    if r.status_code == 200:
                        r = await c.get(f"{base}/public/litellm_model_cost_map")
                        if r.status_code == 200 and servedmap.version_of(r.json()) == version:
                            break
                    log.warning(
                        "replica %s not on map %s (attempt %d): HTTP %s", ip, version, attempt + 1, r.status_code
                    )
                except httpx.ConnectError as e:  # not running or still booting (converge re-checks it)
                    log.info("replica %s not reachable (%s); skipped", ip, e)
                    if unreachable is not None:
                        unreachable.append(ip)
                    break
                except (httpx.HTTPError, ValueError) as e:
                    log.warning("replica %s not on map %s (attempt %d): %s", ip, version, attempt + 1, e)
                if attempt < RELOAD_TRIES:
                    await sleep(RELOAD_GAP_S)
            else:
                lagging.append(ip)
    return lagging


async def reconcile(sessions: Sessions, version: str, **kw: Any) -> list[str]:
    """Every replica on `version`, else a `reconcile_drift` alert (the next run retries)."""
    lagging = await reload_replicas(version, **kw)
    async with sessions() as s, s.begin():
        if lagging:
            log.error("model map %s not loaded on replicas %s", version, lagging)
            await _alert(s, "reconcile_drift", {"model_map": version, "replicas": lagging})
        else:
            await _resolve(s, "reconcile_drift")
    return lagging


async def converge(sessions: Sessions, version: str, **kw: Any) -> list[str]:
    """`reconcile`, repeated every BOOT_RETRY_S while a replica refuses connections, for at most BOOT_WINDOW_S: a
    booting LiteLLM loads the map before it listens, so it can miss a map that went live in between."""
    sleep = kw.get("sleep", asyncio.sleep)
    waited = 0.0
    while True:
        unreachable: list[str] = []
        lagging = await reconcile(sessions, version, **kw, unreachable=unreachable)
        if not unreachable or waited >= BOOT_WINDOW_S:
            if unreachable:
                log.warning("replicas %s unreachable for %.0f s; the next run retries", unreachable, waited)
            return lagging
        await sleep(BOOT_RETRY_S)
        waited += BOOT_RETRY_S


# ---------------------------------------------------------------------------------------------- service

_state: dict[str, Any] = {}


def _deps() -> tuple[Sessions, Any]:
    from .. import settings
    from ..identity import store

    return store.sessions(), settings.load()


def _replicas_kw(cfg: Any) -> dict[str, Any]:
    return {
        "host": cfg.litellm_replicas_host,
        "port": httpx.URL(cfg.litellm_url).port or 4000,
        "master_key": cfg.require("litellm_master_key"),
    }


async def _hourly() -> None:
    sessions, cfg = _deps()
    me = uuid.uuid4().hex
    while True:
        try:
            r = ledger_client.connect(cfg.redis_url)
            await connect_form.mirror_base_hosts(r, cfg.config_file)  # not only the lock holder: it may have no file
            if await r.set(LOCK, me, nx=True, ex=int(INTERVAL_S) - 60):
                new = await run_once(sessions, cfg.model_map_dir, cfg.config_file)
                await refresh_generated(sessions, cfg.model_map_dir)
                live = await sync_live(sessions)
                if new:
                    await r.publish(Channel.MAP_VERSION, json.dumps({"kc_map_version": new}))
                await converge(sessions, live, **_replicas_kw(cfg))
            await r.aclose()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("catalog run failed")
        await asyncio.sleep(INTERVAL_S)


async def _listen() -> None:
    sessions, cfg = _deps()
    while True:
        try:
            pubsub = ledger_client.connect(cfg.redis_url, timeout_s=None).pubsub()  # type: ignore[arg-type]
            await pubsub.subscribe(Channel.MAP_VERSION)
            await sync_live(sessions)
            async for msg in pubsub.listen():
                if msg.get("type") == "message":
                    await sync_live(sessions)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("map version listener lost redis-kc; retrying", exc_info=True)
            await asyncio.sleep(1)


async def start() -> None:
    sessions, cfg = _deps()
    try:
        log.info("served model map %s", await ensure_live(sessions, cfg.model_map_dir))
    except (OSError, ValueError, KeyError):  # no base map yet: /internal/model-cost-map.json answers 503
        log.exception("no served model map at startup")
    try:
        await refresh_generated(sessions, cfg.model_map_dir)
        r = ledger_client.connect(cfg.redis_url)
        await connect_form.mirror_base_hosts(r, cfg.config_file)
        await r.aclose()
    except Exception:  # the hand-written providers stay connectable; the hourly run retries
        log.exception("generated provider definitions or base-host mirror failed at startup")
    _state["tasks"] = [
        asyncio.create_task(_listen(), name="map-version"),
        asyncio.create_task(_hourly(), name="catalog"),
    ]


async def stop() -> None:
    for task in _state.pop("tasks", []):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
