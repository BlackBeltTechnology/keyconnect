"""Read the routing view from redis-kc (`load`) and keep the replica's in-memory copy (`Copy`, degraded mode).

Only the strategy's hot path calls `load`: one round trip (Lua `kc_view`, routing latency budget). Every redis error
or a command over 500 ms raises `LedgerUnavailable` and the strategy routes from the copy instead.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import redis.asyncio
import redis.exceptions

from keyconnect_plugin import quota as q
from keyconnect_plugin.ledger import keys
from keyconnect_plugin.ledger.client import LedgerUnavailable
from keyconnect_plugin.ledger.ops import source
from keyconnect_plugin.routing import Snapshot, spare_order_of

log = logging.getLogger("keyconnect.state")
COPY_REFRESH_S = 30
FIRST_RETRY_S = 2
REDIS_ERRORS = (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError, TimeoutError, OSError)


@dataclass(frozen=True)
class Caller:
    user_id: str
    group_id: str
    group_state: str  # one | none | many
    enabled: bool = True


def _f(h: dict[str, str], k: str, default: float = 0.0) -> float:
    v = h.get(k)
    try:
        return float(v) if v not in (None, "") else default
    except ValueError:
        return default


def _i(h: dict[str, str], k: str) -> int:
    return int(_f(h, k))


def parse_caller(user_id: str, h: dict[str, str]) -> Caller | None:
    if not h:
        return None
    return Caller(user_id, h.get("group_id", ""), h.get("group_state", "none"), h.get("enabled", "1") != "0")


def parse_account(account_id: str, h: dict[str, str], models: set[str], **extra: Any) -> q.Account:
    limit = h.get("limit_pct")
    return q.Account(
        account_id=account_id,
        owner=h.get("owner", ""),
        group_id=h.get("group", ""),
        plan=h.get("plan", "subscription_window"),
        family=h.get("family") or h.get("provider", ""),
        status=h.get("status", "active"),
        deployment_id=h.get("deployment_id", ""),
        models=frozenset(models),
        sharing=h.get("sharing") == "1",
        limit_pct=float(limit) if limit not in (None, "") else None,
        leftovers=h.get("leftovers") == "1",
        weekly_budget_usd=_f(h, "weekly_budget_usd"),
        parallel_limit=_i(h, "parallel_limit"),
        token_expires_ms=_i(h, "token_expires_ms"),
        refresh_failures=_i(h, "refresh_failures"),
        refresh_first_fail_ms=_i(h, "refresh_first_fail_ms"),
        request_allowance=_f(h, "request_allowance"),
        multipliers={k: float(v) for k, v in json.loads(h.get("multipliers") or "{}").items()},
        **extra,
    )


def _cooldowns(cool: dict[str, str], coolm: dict[str, str], model: str, now_ms: int) -> dict[str, Any]:
    """The account cooldown, and the requested model's per-(account, model) refusal while it runs (failure
    "model" cooldown): the account is closed for this model only."""
    until = _i(cool, "until_ms")
    try:
        refusal = json.loads(coolm[model]) if model in coolm else None
    except ValueError:
        refusal = None
    if not isinstance(refusal, dict) or int(refusal.get("until_ms") or 0) <= now_ms:
        return {"cooldown_until_ms": until}
    return {"cooldown_until_ms": max(until, int(refusal["until_ms"])), "model_refusal": refusal}


def _shared(row: list | None) -> dict[str, Any]:
    """A provider shared with all groups (D18): the caller's group cap, spend and oldest spend of the week."""
    if not row:
        return {}
    cap, spend, oldest = [*row, None, None, None][:3]
    return {
        "shared_all": True,
        "group_cap_pct": float(cap) if cap else 0.0,
        "group_spend_7d": float(spend or 0),
        "group_spend_oldest_ms": int(float(oldest)) if oldest else 0,
    }


def parse_holds(h: dict[str, str], now_ms: int) -> tuple[q.Hold, ...]:
    out = []
    for raw in h.values():
        parts = raw.split("|")
        if len(parts) == 4 and int(float(parts[3])) > now_ms:
            out.append(q.Hold(parts[0], parts[1], float(parts[2])))
    return tuple(out)


async def load_caller(r: redis.asyncio.Redis, user_id: str) -> Caller | None:
    try:
        return parse_caller(user_id, await r.hgetall(keys.user(user_id=user_id)))  # type: ignore[arg-type]
    except REDIS_ERRORS as e:
        raise LedgerUnavailable(type(e).__name__) from e


async def load(
    r: redis.asyncio.Redis, caller: Caller, model: str, deployments: set[str], key_hash: str, conv: str, now_ms: int
) -> Snapshot:
    try:
        return await _load(r, caller, model, deployments, key_hash, conv, now_ms)
    except REDIS_ERRORS as e:
        raise LedgerUnavailable(type(e).__name__) from e


def _hash(flat: list[str]) -> dict[str, str]:
    return dict(zip(flat[::2], flat[1::2], strict=True))


_VIEW: dict[str, Any] = {}  # one Script object (sha computed once), called with each client


def _view_script(r: redis.asyncio.Redis) -> Any:
    if "kc_view" not in _VIEW:
        _VIEW["kc_view"] = r.register_script(source("kc_view"))
    return _VIEW["kc_view"]


async def _load(
    r: redis.asyncio.Redis, caller: Caller, model: str, deployments: set[str], key_hash: str, conv: str, now_ms: int
) -> Snapshot:
    uid, gid = caller.user_id, caller.group_id
    ks = [
        keys.group_accounts(group_id=gid),
        keys.queue(user_id=uid),
        keys.pin(key_hash=key_hash, conv_hash=conv),
        keys.cost_history(user_id=uid, model=model),
        keys.group_rules(group_id=gid),
    ]
    args = [now_ms, q.ACTIVE_MS, q.WEEK_MS, ",".join(sorted(q.DOLLAR_PLANS)), gid, *sorted(deployments)]
    queue, pin_account, hist, rows, rules = await _view_script(r)(keys=ks, args=args, client=r)
    accounts: dict[str, q.Account] = {}
    for a, head, models, cool, resv, infl, act, pins, spend, wins, gifts, coolm, shared in rows:
        windows = []
        attrs: dict[str, dict[str, str]] = {}
        for name, wh, rate, attr in wins:
            w = _hash(wh)
            attrs[name] = _hash(attr)
            windows.append(
                q.Window(
                    name,
                    _f(w, "used_pct"),
                    _i(w, "reset_ms"),
                    _i(w, "observed_ms"),
                    _i(w, "length_s"),
                    rate=float(rate) if rate else None,
                )
            )
        gift_list = []
        for g, gh_flat, gspend in gifts:
            gh = _hash(gh_flat)
            gift_list.append(
                q.Gift(
                    g,
                    gh.get("receiver", ""),
                    _f(gh, "amount"),
                    gh.get("status", "active"),
                    _i(gh, "ends_ms"),
                    _i(gh, "approved_ms"),
                    used_pct={w.name: _f(attrs[w.name], f"gift:{g}") for w in windows},
                    spend_7d=float(gspend),
                )
            )
        accounts[a] = parse_account(
            a,
            _hash(head),
            set(models),
            **_cooldowns(_hash(cool), _hash(coolm), model, now_ms),
            windows=tuple(windows),
            holds=parse_holds(_hash(resv), now_ms),
            gifts=tuple(gift_list),
            spend_7d=float(spend),
            active={u: int(float(s)) for u, s in zip(act[::2], act[1::2], strict=True)},
            inflight={u: int(n) for u, n in _hash(infl).items()},
            pins=int(pins),
            group_used_pct={w.name: _f(attrs[w.name], q.shared_lane(gid)) for w in windows} if shared else {},
            **_shared(shared),
        )
    weighted, usd = [], []
    for entry in hist:
        wt, _, lu = entry.partition("|")
        weighted.append(float(wt or 0))
        usd.append(float(lu or 0))
    return Snapshot(
        uid, gid, accounts, tuple(queue), pin_account, tuple(weighted), tuple(usd), model, spare_order_of(rules or None)
    )


@dataclass
class Copy:
    """The replica's in-memory copy of membership, own-account state and queues (degraded mode)."""

    users: dict[str, Caller] = field(default_factory=dict)
    accounts: dict[str, q.Account] = field(default_factory=dict)
    queues: dict[str, tuple[str, ...]] = field(default_factory=dict)
    loaded_at: float = 0.0
    ready: bool = False  # a copy was loaded from a rehydrated redis-kc (`kc:mirror:ready`): replica readiness

    @property
    def loaded(self) -> bool:
        return self.loaded_at > 0

    def snapshot(self, user_id: str) -> Snapshot | None:
        c = self.users.get(user_id)
        if c is None:
            return None
        own = {i: a for i, a in self.accounts.items() if a.owner == user_id}
        return Snapshot(user_id, c.group_id, own, self.queues.get(user_id, ()))

    async def refresh(self, r: redis.asyncio.Redis) -> None:
        users: dict[str, Caller] = {}
        accounts: dict[str, q.Account] = {}
        queues: dict[str, tuple[str, ...]] = {}
        mirror_ready = bool(await r.exists(keys.mirror_ready()))
        user_keys = [k async for k in r.scan_iter(match="kc:user:*", count=1000)]
        acct_keys = [k async for k in r.scan_iter(match="kc:acct:*", count=1000) if k.count(":") == 2]
        p = r.pipeline(transaction=False)
        for k in user_keys:
            p.hgetall(k)
            p.lrange(keys.queue(user_id=k[8:]), 0, -1)
        res = await p.execute()
        for i, k in enumerate(user_keys):
            c = parse_caller(k[8:], res[2 * i])
            if c is not None:
                users[c.user_id] = c
                queues[c.user_id] = tuple(res[2 * i + 1])
        p = r.pipeline(transaction=False)
        for k in acct_keys:
            a = k[8:]
            p.hgetall(k)
            p.smembers(keys.account_models(account_id=a))
            p.hget(keys.cooldown(account_id=a), "until_ms")
        res = await p.execute()
        for i, k in enumerate(acct_keys):
            h, models, until = res[3 * i : 3 * i + 3]
            if h:
                accounts[k[8:]] = parse_account(k[8:], h, models, cooldown_until_ms=int(float(until or 0)))
        self.users, self.accounts, self.queues, self.loaded_at = users, accounts, queues, time.time()
        self.ready = self.ready or mirror_ready

    async def run(
        self, r: redis.asyncio.Redis, every_s: float = COPY_REFRESH_S, first_retry_s: float = FIRST_RETRY_S
    ) -> None:
        """Refresh every `every_s`; every `first_retry_s` until the first ready copy (cold start, readiness)."""
        while True:
            try:
                await self.refresh(r)
            except Exception as e:  # keep the last copy; next round retries
                log.warning("keyconnect: ledger copy refresh failed: %s", type(e).__name__)
            await asyncio.sleep(every_s if self.ready else first_retry_s)
