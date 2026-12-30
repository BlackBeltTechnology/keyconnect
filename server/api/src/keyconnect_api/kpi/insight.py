"""Model insight from Artificial Analysis (usage-kpis; design D9). Display only: never routing, pricing or quota.

`run_once` fetches `GET /api/v2/language/models` with the shared key when due: 24 h after the last success and
never sooner than 1 h after the last attempt (a failure keeps the cached copy). The fetch goes through the
outbound guard (allowlisted https host, public address, no redirects, 30 s, 50,000,000 bytes). AA ids map to
KeyConnect model ids only through the explicit map in the git-managed config file (`modelInsight.map:
{<aa id>: <provider/model>}`); every other AA id is stored as unmatched (`model_insight_map.model_id` NULL),
logged, and shown beside no model.
"""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import outbound
from ..db.models import ModelInsight, ModelInsightMap, Setting

log = logging.getLogger("keyconnect.kpi.insight")
AA_URL = "https://artificialanalysis.ai/api/v2/language/models"
POLICY = outbound.Policy(frozenset({"artificialanalysis.ai"}), max_bytes=50_000_000, timeout_s=30.0)
ATTRIBUTION = "Data from Artificial Analysis"
ATTRIBUTION_URL = "https://artificialanalysis.ai"
DAY_MS = 86_400_000
RETRY_MS = 3_600_000
STATE_KEY = "kpi.model_insight"
Fetch = Callable[..., Awaitable[httpx.Response]]


def load_map(config_file: str | Path) -> dict[str, str] | None:
    """`modelInsight.map` of the config file; None without a file (another server may have it: the stored map stays)."""
    try:
        data = yaml.safe_load(Path(config_file).read_text()) or {}
    except FileNotFoundError:
        return None
    raw = (data.get("modelInsight") or {}).get("map") or {}
    return {str(k): str(v) for k, v in raw.items() if v}


def due(state: dict[str, Any], now_ms: int) -> bool:
    if now_ms - int(state.get("last_attempt_ms", 0)) < RETRY_MS:
        return False
    return now_ms - int(state.get("last_ok_ms", 0)) >= DAY_MS


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None


def _obj(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def normalise(payload: Any) -> list[dict[str, Any]]:
    """AA models -> [{aa_id, name, intelligence_index, median_speed_tps, median_ttft_s, price_*_per_mtok}]."""
    items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ValueError("no data list")
    out = []
    for m in items:
        if not isinstance(m, dict):
            continue
        aa_id = m.get("slug") or m.get("id")
        if not isinstance(aa_id, str) or not aa_id:
            continue
        ev = _obj(m.get("evaluations"))
        pr = _obj(m.get("pricing"))
        out.append(
            {
                "aa_id": aa_id,
                "name": m.get("name") if isinstance(m.get("name"), str) else aa_id,
                "intelligence_index": _num(ev.get("artificial_analysis_intelligence_index")),
                "median_speed_tps": _num(m.get("median_output_tokens_per_second")),
                "median_ttft_s": _num(m.get("median_time_to_first_token_seconds")),
                "price_input_per_mtok": _num(pr.get("price_1m_input_tokens")),
                "price_output_per_mtok": _num(pr.get("price_1m_output_tokens")),
            }
        )
    return out


def build_map(aa_ids: list[str], mapping: dict[str, str]) -> dict[str, str | None]:
    """Explicit map only: an AA id without an entry is unmatched (None), never guessed from a similar name."""
    out = {a: mapping.get(a) for a in aa_ids}
    unmatched = sorted(a for a, m in out.items() if m is None)
    if unmatched:
        log.warning("model insight: %d unmatched Artificial Analysis ids: %s", len(unmatched), ", ".join(unmatched))
    return out


async def _state(s: AsyncSession) -> dict[str, Any]:
    row = await s.get(Setting, STATE_KEY)
    return dict(row.value) if row else {}


async def _save_state(s: AsyncSession, value: dict[str, Any]) -> None:
    stmt = insert(Setting).values(key=STATE_KEY, value=value)
    await s.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={"value": value}))


async def run_once(
    sessions: async_sessionmaker[AsyncSession],
    now_ms: int,
    api_key: str | None,
    mapping: dict[str, str] | None,
    fetch: Fetch = outbound.fetch,
) -> bool:
    """One daily-fetch check; True when a new copy replaced the cache."""
    if not api_key:
        return False
    async with sessions() as s, s.begin():
        state = await _state(s)
        if not due(state, now_ms):
            return False
        state["last_attempt_ms"] = now_ms
        await _save_state(s, state)
    try:
        resp = await fetch(AA_URL, POLICY, headers={"x-api-key": api_key, "accept": "application/json"})
        if resp.status_code != 200:
            raise ValueError(f"HTTP {resp.status_code}")
        models = normalise(resp.json())
    except (outbound.OutboundRefused, outbound.OutboundFailed, ValueError) as e:
        log.warning("model insight fetch failed, keeping the cached copy: %s", e)
        return False
    if mapping is None:
        async with sessions() as s:
            q = select(ModelInsightMap.aa_id, ModelInsightMap.model_id).where(ModelInsightMap.model_id.is_not(None))
            mapping = {a: str(m) for a, m in (await s.execute(q)).all()}
    ids = build_map([m["aa_id"] for m in models], mapping)
    at = datetime.fromtimestamp(now_ms / 1000, UTC)
    async with sessions() as s, s.begin():
        s.add(ModelInsight(fetched_at=at, payload={"models": models}))
        await s.flush()
        newest = select(ModelInsight.id).order_by(ModelInsight.fetched_at.desc(), ModelInsight.id.desc()).limit(1)
        await s.execute(delete(ModelInsight).where(ModelInsight.id.not_in(newest.scalar_subquery())))
        await s.execute(delete(ModelInsightMap))
        if ids:
            await s.execute(
                insert(ModelInsightMap).values([{"aa_id": a, "model_id": m, "updated_at": at} for a, m in ids.items()])
            )
        await _save_state(s, {**state, "last_ok_ms": now_ms})
    log.info("model insight: %d models, %d mapped", len(models), sum(1 for m in ids.values() if m))
    return True


async def view(s: AsyncSession, usable: set[str] | None) -> dict[str, Any]:
    """The cached copy for the route: mapped models only, limited to `usable` (None = every mapped model)."""
    row = (await s.scalars(select(ModelInsight).order_by(ModelInsight.fetched_at.desc()).limit(1))).first()
    out: dict[str, Any] = {
        "fetched_at": None,
        "attribution": ATTRIBUTION,
        "attribution_url": ATTRIBUTION_URL,
        "models": [],
    }
    if row is None:
        return out
    mapping = dict((await s.execute(select(ModelInsightMap.aa_id, ModelInsightMap.model_id))).all())
    out["fetched_at"] = row.fetched_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    for m in row.payload.get("models", []):
        model = mapping.get(m["aa_id"])
        if model and (usable is None or model in usable):
            out["models"].append({"model": model, **{k: m.get(k) for k in _FIELDS}})
    out["models"].sort(key=lambda x: x["model"])
    return out


_FIELDS = ("intelligence_index", "median_speed_tps", "median_ttft_s", "price_input_per_mtok", "price_output_per_mtok")
