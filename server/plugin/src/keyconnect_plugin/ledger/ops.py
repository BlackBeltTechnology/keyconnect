"""Atomic ledger ops: the Lua scripts in `ledger/lua/<op>.lua`, signatures in `keys.OPS`.

Each script is prefixed with `lua/_lib.lua`. Redis failures and timeouts surface as `LedgerUnavailable`
(the strategy then runs degraded). Times are epoch ms.
"""

import json
from functools import cache
from importlib import resources
from typing import Any

import redis.asyncio
import redis.exceptions

from keyconnect_plugin.ledger import keys
from keyconnect_plugin.ledger.client import LedgerUnavailable

RESERVATION_TTL_MS = 600_000  # 10 min after the last heartbeat
HEARTBEAT_EVERY_S = 120
PIN_TTL_MS = 3_600_000
NO_GIFT = "-"  # gift id placeholder for the gift_spend key when the hold is not on a gift lane
NO_GROUP = "-"  # group id placeholder for the shared_spend key when the hold is not on a `shared:` lane


class RoomTaken(Exception):
    """Concurrent holds took the room the decision saw; decide again on a fresh view."""


@cache
def source(op: str) -> str:
    lua = resources.files("keyconnect_plugin.ledger") / "lua"
    return (lua / "_lib.lua").read_text() + "\n" + (lua / f"{op}.lua").read_text()


class Ledger:
    """Op wrappers bound to one async redis-kc client."""

    def __init__(self, r: redis.asyncio.Redis):
        self.r = r
        self._scripts = {op: r.register_script(source(op)) for op in keys.OPS}

    async def _run(self, op: str, ks: list[str], args: list[Any]) -> Any:
        assert len(ks) == len(keys.OPS[op].keys) or op == "kc_mirror_apply", op
        try:
            return await self._scripts[op](keys=ks, args=args)
        except (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError, TimeoutError, OSError) as e:
            raise LedgerUnavailable(f"{op}: {type(e).__name__}") from e

    @staticmethod
    def _resv_keys(request_id: str, account_id: str) -> list[str]:
        return [
            keys.reservation(request_id=request_id),
            keys.account_reservations(account_id=account_id),
            keys.reservation_expiry(),
        ]

    async def reserve(
        self,
        request_id: str,
        account_id: str,
        user_id: str,
        lane: str,
        amount: float,
        unit: str,
        now_ms: int,
        ttl_ms: int = RESERVATION_TTL_MS,
        base_held: float = 0.0,
        slack: float | None = None,
        user_cap: int | None = None,
    ) -> bool:
        """True reserved, False already held here; `RoomTaken` when holds grew past `slack` since the read, or the
        caller already has `user_cap` requests in flight on the account."""
        ks = [*self._resv_keys(request_id, account_id), keys.inflight(account_id=account_id)]
        check = -1.0 if slack is None else slack
        cap = -1 if user_cap is None else user_cap
        args = [request_id, account_id, user_id, lane, _num(amount), unit, now_ms, ttl_ms, _num(base_held), _num(check)]
        args.append(cap)
        got = await self._run("kc_reserve", ks, args)
        if got == -1:
            raise RoomTaken(account_id)
        return bool(got)

    async def heartbeat(self, request_id: str, account_id: str, now_ms: int, ttl_ms: int = RESERVATION_TTL_MS) -> bool:
        return bool(
            await self._run("kc_heartbeat", self._resv_keys(request_id, account_id), [request_id, now_ms, ttl_ms])
        )

    async def release(self, request_id: str, account_id: str) -> bool:
        ks = [*self._resv_keys(request_id, account_id), keys.inflight(account_id=account_id)]
        return bool(await self._run("kc_release", ks, [request_id]))

    async def settle(
        self,
        request_id: str,
        account_id: str,
        user_id: str,
        model: str,
        gift_id: str | None,
        now_ms: int,
        cost_pct: float,
        cost_usd: float,
        weighted_tokens: float,
        list_usd: float,
        shared_group: str | None = None,
        lane_field: str = "",
    ) -> int:
        """`shared_group`: the hold was on lane `shared:<group>` of a provider shared with all groups (D18).
        `lane_field`: the lane's field in `attribution`. 0 = settled before, 2 = its window percent was attributed here
        (accounts without quota headers), 1 = the caller attributes it."""
        ks = [
            *self._resv_keys(request_id, account_id),
            keys.inflight(account_id=account_id),
            keys.spend(account_id=account_id),
            keys.gift_spend(gift_id=gift_id or NO_GIFT),
            keys.cost_history(user_id=user_id, model=model),
            keys.shared_spend(account_id=account_id, group_id=shared_group or NO_GROUP),
            keys.account_windows(account_id=account_id),
        ]
        args = [request_id, now_ms, _num(cost_pct), _num(cost_usd), _num(weighted_tokens), _num(list_usd)]
        return int(await self._run("kc_settle", ks, [*args, account_id, lane_field]))

    async def actual_cost(
        self, request_id: str, account_id: str, gift_id: str | None, usd: float, shared_group: str | None = None
    ) -> bool:
        ks = [
            keys.spend(account_id=account_id),
            keys.gift_spend(gift_id=gift_id or NO_GIFT),
            keys.shared_spend(account_id=account_id, group_id=shared_group or NO_GROUP),
        ]
        return bool(await self._run("kc_actual_cost", ks, [request_id, _num(usd)]))

    async def reap(self, now_ms: int, limit: int = 500) -> int:
        return int(await self._run("kc_reap", [keys.reservation_expiry()], [now_ms, limit]))

    async def observe_window(
        self,
        account_id: str,
        window: str,
        used_pct: float,
        reset_ms: int,
        source: str,
        observed_ms: int,
        length_s: int,
        weighted_tokens: float = 0,
        asked_ms: int | None = None,
    ) -> bool:
        """`asked_ms`: when the usage endpoint was asked (default `observed_ms`); later requests are not in it."""
        args = [window, _num(used_pct), reset_ms, source, observed_ms, length_s, _num(weighted_tokens), account_id]
        args.append(observed_ms if asked_ms is None else asked_ms)
        return bool(await self._run("kc_observe_window", self._window_keys(account_id, window), args))

    @staticmethod
    def _window_keys(account_id: str, window: str) -> list[str]:
        return [
            keys.window(account_id=account_id, window=window),
            keys.account_windows(account_id=account_id),
            keys.tokens_per_pct(account_id=account_id, window=window),
            keys.pending_use(account_id=account_id, window=window),
        ]

    async def forget_window(self, account_id: str, window: str, observed_ms: int) -> bool:
        ks = self._window_keys(account_id, window)
        return bool(await self._run("kc_forget_window", ks, [window, observed_ms, account_id]))

    async def cooldown(self, account_id: str, now_ms: int, reason: str, reset_ms: int = 0) -> int:
        return int(await self._run("kc_cooldown", [keys.cooldown(account_id=account_id)], [now_ms, reason, reset_ms]))

    async def cooldown_model(
        self, account_id: str, now_ms: int, model: str, retry_after_ms: int, status: int, etype: str, message: str
    ) -> int:
        args = [now_ms, model, retry_after_ms, status, etype, message]
        return int(await self._run("kc_cooldown_model", [keys.cooldown_model(account_id=account_id)], args))

    async def cooldown_clear(self, account_id: str, now_ms: int) -> bool:
        return bool(await self._run("kc_cooldown_clear", [keys.cooldown(account_id=account_id)], [now_ms]))

    async def pin(
        self, key_hash: str, conv_hash: str, account_id: str, model: str, now_ms: int, ttl_ms: int = PIN_TTL_MS
    ) -> bool:
        ks = [keys.pin(key_hash=key_hash, conv_hash=conv_hash), keys.account_pins(account_id=account_id)]
        return bool(await self._run("kc_pin", ks, [account_id, model, now_ms, ttl_ms]))

    async def unpin(self, key_hash: str, conv_hash: str, account_id: str) -> bool:
        ks = [keys.pin(key_hash=key_hash, conv_hash=conv_hash), keys.account_pins(account_id=account_id)]
        return bool(await self._run("kc_unpin", ks, []))

    async def mirror_apply(self, ops: list[list[Any]]) -> int:
        touched = list(dict.fromkeys(op[1] for op in ops))
        return int(await self._run("kc_mirror_apply", [keys.mirror_version(), *touched], [json.dumps(ops)]))


def _num(x: float) -> str:
    """Decimal string without float noise (Lua tonumber reads it back)."""
    return format(x, ".10g") if isinstance(x, float) else str(x)
