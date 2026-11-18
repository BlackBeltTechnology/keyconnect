"""Read the routing view from redis-kc (`load`) and keep the replica's in-memory copy (`Copy`, degraded mode).

Only the strategy's hot path calls `load`; it pipelines its reads (about 4 round trips). Every redis error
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
from keyconnect_plugin.routing import Snapshot

log = logging.getLogger("keyconnect.state")
COPY_REFRESH_S = 30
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


async def _load(
    r: redis.asyncio.Redis, caller: Caller, model: str, deployments: set[str], key_hash: str, conv: str, now_ms: int
) -> Snapshot:
    uid, gid = caller.user_id, caller.group_id
    p = r.pipeline(transaction=False)
    p.smembers(keys.group_accounts(group_id=gid))
    p.lrange(keys.queue(user_id=uid), 0, -1)
    p.hget(keys.pin(key_hash=key_hash, conv_hash=conv), "account_id")
    p.lrange(keys.cost_history(user_id=uid, model=model), 0, 19)
    ids, queue, pin_account, hist = await p.execute()
    ids = sorted(ids)

    p = r.pipeline(transaction=False)
    for a in ids:
        p.hgetall(keys.account(account_id=a))
    heads = dict(zip(ids, await p.execute(), strict=True))
    ids = [a for a in ids if heads[a].get("deployment_id") in deployments]

    p = r.pipeline(transaction=False)
    for a in ids:
        p.smembers(keys.account_models(account_id=a))
        p.smembers(keys.account_windows(account_id=a))
        p.hgetall(keys.cooldown(account_id=a))
        p.hgetall(keys.account_reservations(account_id=a))
        p.hgetall(keys.inflight(account_id=a))
        p.zrangebyscore(keys.active(account_id=a), now_ms - q.ACTIVE_MS, "+inf", withscores=True)
        p.zcount(keys.account_pins(account_id=a), now_ms, "+inf")
        p.smembers(keys.account_gifts(account_id=a))
        p.zrangebyscore(keys.spend(account_id=a), now_ms - q.WEEK_MS + 1, "+inf")
    res = await p.execute()
    per = {a: res[i * 9 : (i + 1) * 9] for i, a in enumerate(ids)}

    p = r.pipeline(transaction=False)
    plan: list[tuple[str, str, str]] = []  # (account, kind, name)
    for a, (_, wins, *_rest, gifts, _spend) in per.items():
        for w in sorted(wins):
            p.hgetall(keys.window(account_id=a, window=w))
            p.hget(keys.tokens_per_pct(account_id=a, window=w), "rate")
            plan += [(a, "win", w), (a, "rate", w)]
        for g in sorted(gifts):
            p.hgetall(keys.gift(gift_id=g))
            p.zrangebyscore(keys.gift_spend(gift_id=g), now_ms - q.WEEK_MS + 1, "+inf")
            plan += [(a, "gift", g), (a, "giftspend", g)]
    res2 = await p.execute()
    got: dict[tuple[str, str, str], Any] = dict(zip(plan, res2, strict=True))

    # gift use per window lives in the attribution hash of the window's current reset
    p = r.pipeline(transaction=False)
    attr_plan: list[tuple[str, str, str]] = []
    for a, kind, w in plan:
        if kind == "win" and got[(a, kind, w)]:
            reset = got[(a, kind, w)].get("reset_ms", "0")
            p.hgetall(keys.attribution(account_id=a, window=w, reset_ms=reset))
            attr_plan.append((a, "attr", w))
    attrs = dict(zip(attr_plan, await p.execute(), strict=True)) if attr_plan else {}

    accounts: dict[str, q.Account] = {}
    for a, (models, wins, cool, resv, infl, act, pins, gifts, spend) in per.items():
        windows = []
        for w in sorted(wins):
            wh = got[(a, "win", w)]
            if not wh:
                continue
            rate = got[(a, "rate", w)]
            windows.append(
                q.Window(
                    w,
                    _f(wh, "used_pct"),
                    _i(wh, "reset_ms"),
                    _i(wh, "observed_ms"),
                    _i(wh, "length_s"),
                    rate=float(rate) if rate else None,
                )
            )
        gift_list = []
        for g in sorted(gifts):
            gh = got[(a, "gift", g)]
            if not gh:
                continue
            used = {w.name: _f(attrs.get((a, "attr", w.name)) or {}, f"gift:{g}") for w in windows}
            gspend = sum(float(m.rsplit("|", 1)[1]) for m in got[(a, "giftspend", g)])
            gift_list.append(
                q.Gift(
                    g,
                    gh.get("receiver", ""),
                    _f(gh, "amount"),
                    gh.get("status", "active"),
                    _i(gh, "ends_ms"),
                    _i(gh, "approved_ms"),
                    used_pct=used,
                    spend_7d=gspend,
                )
            )
        accounts[a] = parse_account(
            a,
            heads[a],
            models,
            cooldown_until_ms=_i(cool, "until_ms"),
            windows=tuple(windows),
            holds=parse_holds(resv, now_ms),
            gifts=tuple(gift_list),
            spend_7d=sum(float(m.rsplit("|", 1)[1]) for m in spend),
            active={u: int(s) for u, s in act},
            inflight={u: int(n) for u, n in infl.items()},
            pins=int(pins),
        )
    weighted, usd = [], []
    for entry in hist:
        wt, _, lu = entry.partition("|")
        weighted.append(float(wt or 0))
        usd.append(float(lu or 0))
    return Snapshot(uid, gid, accounts, tuple(queue), pin_account, tuple(weighted), tuple(usd), model)


@dataclass
class Copy:
    """The replica's in-memory copy of membership, own-account state and queues (degraded mode)."""

    users: dict[str, Caller] = field(default_factory=dict)
    accounts: dict[str, q.Account] = field(default_factory=dict)
    queues: dict[str, tuple[str, ...]] = field(default_factory=dict)
    loaded_at: float = 0.0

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

    async def run(self, r: redis.asyncio.Redis, every_s: float = COPY_REFRESH_S) -> None:
        while True:
            try:
                await self.refresh(r)
            except Exception as e:  # keep the last copy; next round retries
                log.warning("keyconnect: ledger copy refresh failed: %s", type(e).__name__)
            await asyncio.sleep(every_s)
