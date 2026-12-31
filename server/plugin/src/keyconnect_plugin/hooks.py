"""KeyConnect callback for LiteLLM (`litellm_settings.callbacks: keyconnect_plugin.hooks.proxy_handler_instance`).

- pre-call hook: checks the routing strategy is installed (re-installs; 503 `keyconnect_routing_unavailable`
  when that fails), validates and remembers the request context (caller, key hash, conversation). It never
  routes (gateway-runtime "Pre-call hook does not route").
- routing strategy (`route`): redis-kc view -> `routing.decide` -> reserve, pin, active set, heartbeat.
- deployment pre-call hook: Claude Code compat on Claude subscription deployments (`compat.claude_code.apply`,
  settings mirrored by keyconnect-api in `kc:cfg:compat`, re-read every `COMPAT_TTL_S`).
- deployment failure hook: provider-origin cooldowns (account, or one (account, model) for a Claude subscription
  model refusal) and refresh asks (spike 2.9).
- success / failure hooks: settle or release, observe nothing else, write one `RequestEvent`.
- output guard: non-streamed in the success hook, streamed in the iterator hook (spike 2.14).
- unrepresentable items (4.19): the deployment-level success / streaming hooks see the upstream Responses objects
  before LiteLLM's chat bridge drops unknown items; they note the item, the proxy-level hooks refuse.
Request context is process-local, keyed by `litellm_call_id` (one worker per container).
"""

import asyncio
import contextlib
import functools
import json
import logging
import os
import re
import sys
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field, replace
from typing import Any

from litellm.integrations.custom_logger import CustomLogger
from litellm.router import CustomRoutingStrategyBase

from keyconnect_plugin import (
    aliases,
    basehost,
    capabilities,
    convkey,
    failure,
    gemini_code_assist,
    guard,
    logscrub,
    quota,
    quota_headers,
    ratelimit_headers,
    readiness,
    routing,
    servedmap,
    signature_guard,
    state,
    thinking_guard,
)
from keyconnect_plugin.compat import claude_code, prompt_cache
from keyconnect_plugin.events import (
    REQUEST_STREAM,
    SIGNAL_STREAM,
    STREAM_RETENTION_MS,
    Dialect,
    Origin,
    RequestEvent,
    Signal,
    SignalKind,
    Source,
    StatusClass,
)
from keyconnect_plugin.ledger import client, keys
from keyconnect_plugin.ledger.client import LedgerUnavailable
from keyconnect_plugin.ledger.ops import HEARTBEAT_EVERY_S, Ledger, RoomTaken

log = logging.getLogger("keyconnect")
thinking_guard.install()  # D2: no stripped-thinking retry inside LiteLLM's /v1/messages handler (4.10)
signature_guard.install()  # D2: a /v1/messages thinking block opens unsigned, its signature sent once (GEM-6)
logscrub.install()  # WP-websec: provider error text (may echo the prompt) out of every log line (E165)
CTX_MAX_AGE_S = 3600
DATED = re.compile(r"^(.+)-(\d{8}|\d{4}-\d{2}-\d{2})$")  # a dated snapshot of an alias (`claude-haiku-4-5-20251001`)
COMPAT_TTL_S = 5.0  # `kc:cfg:compat` re-read interval: a config change applies without reconnecting accounts
STREAM_TOTAL_S = 600  # cooldown rules: a stream longer than this is a provider timeout (first byte: stream_timeout)
REFRESH_ASK_TTL_S = 60
REFRESH_WAIT_S = 10.0  # the only source's token expired: wait this long for its background refresh
REFRESH_POLL_S = 0.2
RACE_TRIES = 8  # decide + atomic reserve attempts when concurrent holds take the room (7.52)


@dataclass
class Ctx:
    call_id: str
    user_id: str
    key_hash: str
    dialect: Dialect
    conv: str
    started: float = field(default_factory=time.time)
    streamed: bool = False
    group_id: str = ""
    model: str = ""
    choice: routing.Choice | None = None
    degraded: bool = False
    refresh_waited: bool = False  # waited once for an expired only source's refresh
    failover: bool = False
    finished: bool = False
    empty: bool = False
    heartbeat: asyncio.Task | None = None
    first_byte: float | None = None
    no_retry: BaseException | None = None  # provider answer that must reach the client unretried (3.22)
    deadline: asyncio.TimerHandle | None = None  # stream total limit before the first chunk
    pinned: bool = False  # the turn carried a pin (kept or moved)
    unauthorized: BaseException | None = None  # provider 401 of a failed attempt: answered when no retry is possible
    route_ms: float = 0.0  # strategy + reservation time, summed over attempts (routing latency budget)
    client_ua: str = ""  # the client's user-agent (Claude Code compat skips Claude Code itself)
    model_refused: BaseException | None = None  # provider per-model refusal of a failed attempt
    refused_deps: set[str] = field(default_factory=set)  # deployments that refused the model in this request
    model_refusal: dict[str, Any] | None = None  # every serving account refused the model: the refusal to answer
    failed: tuple[BaseException, failure.Failure] | None = None  # last provider error of this request
    retry_after_s: int | None = None  # when the next account opens, for the answer with that error
    asked: set[str] = field(default_factory=set)  # accounts this request was sent to
    reported: bool = False  # the running attempt's failure is counted
    again: set[str] = field(default_factory=set)  # deployments whose connection dropped once: asked a second time


def dialect_of(data: dict[str, Any]) -> Dialect:
    url = str((data.get("proxy_server_request") or {}).get("url") or "")
    if "/messages" in url:
        return Dialect.MESSAGES
    if "/chat/completions" in url:
        return Dialect.CHAT
    return Dialect.RESPONSES


def _key_of(deployment_id: Any) -> str:
    """The credential of a deployment, to take it out of the provider's error text."""
    with contextlib.suppress(Exception):
        params = _router().get_deployment(model_id=str(deployment_id)).litellm_params
        return str(params.get("api_key") or "")
    return ""


RETRY_AFTER = "_kc_retry_after"  # in a failed request's data
CALL_ID = re.compile(r"[\w.:-]{1,256}", re.ASCII)


def previous_deployments(request_kwargs: dict[str, Any]) -> set[str]:
    """Deployments that already failed this request (spike 2.2: LiteLLM re-invokes without excluding them)."""
    out = set(request_kwargs.get("_retry_skipped_deployment_ids") or ())
    for bucket in ("litellm_metadata", "metadata"):
        for crumb in (request_kwargs.get(bucket) or {}).get("previous_models") or ():
            if isinstance(crumb, dict) and crumb.get("deployment_id"):
                out.add(crumb["deployment_id"])
    return out


def _called_deployment(request_data: dict[str, Any]) -> str | None:
    for bucket in ("metadata", "litellm_metadata"):
        mi = (request_data.get(bucket) or {}).get("model_info") or {}
        if mi.get("id"):
            return str(mi["id"])
    return None


def _deployment_id(d: dict[str, Any]) -> str:
    return str((d.get("model_info") or {}).get("id") or "")


def _router() -> Any:
    from litellm.proxy import proxy_server

    return proxy_server.llm_router


class KeyConnectStrategy(CustomRoutingStrategyBase):
    def __init__(self, handler: "KeyConnectHandler"):
        self.handler = handler

    async def async_get_available_deployment(  # type: ignore[override]
        self, model, messages=None, input=None, specific_deployment=False, request_kwargs=None
    ):
        return await self.handler.route(model, request_kwargs or {})

    def get_available_deployment(  # type: ignore[override]
        self, model, messages=None, input=None, specific_deployment=False, request_kwargs=None
    ):
        raise failure.refusal(503, "keyconnect_routing_unavailable", "Synchronous routing is not supported")


class KeyConnectHandler(CustomLogger):
    def __init__(self, redis_url: str | None = None):
        super().__init__()
        self.strategy = KeyConnectStrategy(self)
        self.redis_url = redis_url
        self._r: Any = None
        self._ledger: Ledger | None = None
        self.copy = state.Copy()
        self._copy_task: asyncio.Task | None = None
        self._ready_task: asyncio.Task | None = None
        self.ctx: dict[str, Ctx] = {}
        # call id -> (unrepresentable item, client dialect, started, from a Responses upstream) (4.19)
        self.dropped: dict[str, tuple[str, Dialect, float, bool]] = {}
        self._finishing: set[asyncio.Task] = set()
        self.base_hosts: list[str] = []  # last `kc:cfg:base_hosts` read (redis-kc down: the last one)
        self.compat = claude_code.Settings()  # last good `kc:cfg:compat` (none mirrored yet: the defaults, on)
        self.compat_read = 0.0
        self.short_names: dict[str, str] = {}  # last good `kc:cfg:short_names` (realm admins' short names)
        self.short_read = 0.0
        self.model_settings: dict[str, dict] = {}  # last good `kc:cfg:model_settings` (realm admins' timeouts, D28)
        self.model_settings_read = 0.0

    # ------------------------------------------------------------------ plumbing
    @property
    def r(self) -> Any:
        if self._r is None:
            self._r = client.connect(self.redis_url)
        return self._r

    @property
    def ledger(self) -> Ledger:
        if self._ledger is None:
            self._ledger = Ledger(self.r)
        return self._ledger

    async def now_ms(self) -> int:
        t = time.time()
        if os.environ.get("KEYCONNECT_TEST_CLOCK") == "1":
            with contextlib.suppress(Exception):
                t += int(await self.r.get(keys.test_clock()) or 0) / 1000
        return int(t * 1000)

    def _start_copy(self) -> None:
        if self._copy_task is None or self._copy_task.done():
            self._copy_task = asyncio.get_running_loop().create_task(self.copy.run(self.r))

    def start(self) -> None:
        """At LiteLLM start (the callback module is imported inside the proxy's running loop): the copy loop and
        the readiness listener (`KEYCONNECT_READY_PORT`, 0 = none). Imported elsewhere (tests, tools): nothing."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        gemini_code_assist.bind_loop()
        self._start_copy()
        port = int(os.environ.get("KEYCONNECT_READY_PORT", str(readiness.DEFAULT_PORT)))
        if port and self._ready_task is None:
            app_port = int(os.environ.get("KEYCONNECT_LITELLM_PORT", str(readiness.LITELLM_PORT)))
            self._ready_task = loop.create_task(readiness.serve(self.copy, port, app_port=app_port))

    def installed(self, router: Any) -> bool:
        return getattr(router._core, "_custom_strategy", None) is self.strategy

    def ensure_installed(self) -> None:
        """Per-request check (spikes 2.1, 2.3); no router yet = not serving yet."""
        router = _router()
        if router is None or self.installed(router):
            return
        try:
            router.set_custom_routing_strategy(self.strategy)
            if not self.installed(router):
                raise RuntimeError("the router did not keep the strategy")
        except Exception as e:
            log.error("keyconnect: routing strategy install failed: %s", type(e).__name__)
            raise failure.refusal(503, "keyconnect_routing_unavailable", "KeyConnect routing is unavailable") from e

    def _prune(self) -> None:
        cutoff = time.time() - CTX_MAX_AGE_S
        for cid in [c for c, x in self.ctx.items() if x.started < cutoff]:
            self.ctx.pop(cid, None)
        for cid in [c for c, d in self.dropped.items() if d[2] < cutoff]:
            self.dropped.pop(cid, None)

    # ------------------------------------------------------------------ pre-call (validate only)
    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        self.ensure_installed()
        self._start_copy()
        if not CALL_ID.fullmatch(str(data.get("litellm_call_id") or "-")):  # it is a part of ledger entries
            msg = "x-litellm-call-id may hold letters, digits and . _ : - only, at most 256"
            raise failure.refusal(400, "keyconnect_bad_request", msg)
        meta = getattr(user_api_key_dict, "metadata", None) or {}
        user_id = meta.get("kc_user") if isinstance(meta, dict) else None
        if not user_id:
            raise failure.refusal(403, "keyconnect_forbidden", "This key does not belong to a KeyConnect user")
        if data.get("model") and "/" not in str(data["model"]):
            short = (await self._short_names()).get(str(data["model"]))
            data["model"] = short or bare_to_prefixed(str(data["model"]), _families())
        await self._apply_timeouts(data)
        thinking_guard.note_request(data)
        key_hash = str(getattr(user_api_key_dict, "api_key", None) or getattr(user_api_key_dict, "token", ""))
        await self._check_moved(data, str(user_id))
        conv = await self._conversation(data, key_hash)
        # LiteLLM's response cache cannot be turned off at runtime: no cached answer served or stored (5.4)
        data["cache"] = {**(data.get("cache") or {}), "no-cache": True, "no-store": True}
        _check_client_headers(data)
        _check_input(data)
        _set_session(data, conv, key_hash)
        _drop_proxy_hops(data)
        _allow_code_assist_params(data)
        if "client_metadata" in data:  # LiteLLM's Responses path drops it; extra_body reaches the provider as is
            data["extra_body"] = {**(data.get("extra_body") or {}), "client_metadata": data.pop("client_metadata")}
        cid = str(data.get("litellm_call_id") or "")
        self._prune()
        self.ctx[cid] = Ctx(
            cid,
            user_id,
            key_hash,
            dialect_of(data),
            conv,
            streamed=bool(data.get("stream")),
            model=str(data.get("model") or ""),
            client_ua=_client_ua(data),
        )
        if self.ctx[cid].streamed:
            # LiteLLM's router reads a stream's first chunk itself, before the iterator hook (which caps the rest):
            # a provider sending only keepalives would hold the request past the limit
            task = asyncio.current_task()
            self.ctx[cid].deadline = asyncio.get_running_loop().call_later(
                STREAM_TOTAL_S, self._overdue, self.ctx[cid], task
            )
        return data

    def _overdue(self, ctx: Ctx, task: asyncio.Task | None) -> None:
        if ctx.finished or ctx.first_byte is not None:
            return
        aborting = asyncio.get_running_loop().create_task(self._abort_overdue(ctx, task))
        self._finishing.add(aborting)
        aborting.add_done_callback(self._finished)

    async def _abort_overdue(self, ctx: Ctx, task: asyncio.Task | None) -> None:
        """Cooldown rules: no first chunk at the total limit = provider timeout (cooldown, release, 408 event); the
        request is cancelled, so the client's connection closes."""
        if ctx.choice is not None:
            await self._cooldown(ctx.choice.account.account_id, await self.now_ms(), "timeout", 0)
        f = failure.Failure(Origin.PROVIDER, StatusClass.PROVIDER_ERROR, 408, "timeout", "timeout")
        await self._finish(ctx, settle=None, f=f)
        if task is not None:
            log.warning("keyconnect: stream %s had no first chunk after %s s, aborted", ctx.call_id, STREAM_TOTAL_S)
            task.cancel()

    async def _check_moved(self, data: dict[str, Any], user_id: str) -> None:
        """A `previous_response_id` answered while the caller was in another group: a clear 409 (identity "Group
        changes propagate immediately"), never dropped or rewritten, and not LiteLLM's 403."""
        prev = data.get("previous_response_id")
        if not prev:
            return
        try:
            was = await self.r.get(keys.pin_response_group(response_id=_answer_id(prev)))
            caller = await state.load_caller(self.r, user_id) if was else None
        except Exception:
            return  # redis-kc down: LiteLLM's own check still applies
        if caller is not None and was != caller.group_id:
            msg = "This conversation started in another group. Start a new conversation."
            raise failure.refusal(409, "keyconnect_conversation_moved", msg)

    async def _conversation(self, data: dict[str, Any], key_hash: str) -> str:
        prev = data.get("previous_response_id")
        if prev:
            with contextlib.suppress(Exception):
                known = await self.r.get(keys.pin_response(response_id=_answer_id(prev)))
                if known:
                    return str(known)
        return convkey.conv_hash(data, key_hash)

    # ------------------------------------------------------------------ the strategy
    async def route(self, model: str, request_kwargs: dict[str, Any]) -> dict[str, Any]:
        """`_route`, whose refusals are final: LiteLLM would wait out a short Retry-After and ask again."""
        try:
            return await self._route(model, request_kwargs)
        except Exception as e:
            e.num_retries = 0  # type: ignore[attr-defined]  # read by LiteLLM's retry loop
            raise

    async def _route(self, model: str, request_kwargs: dict[str, Any]) -> dict[str, Any]:
        t0 = time.perf_counter()
        ctx = self.ctx.get(str(request_kwargs.get("litellm_call_id") or ""))
        if ctx is None:
            raise failure.refusal(503, "keyconnect_routing_unavailable", "Request did not pass the KeyConnect hook")
        router = _router()
        candidates = list(router.registry().deployments(model) or []) if router is not None else []
        excluded = previous_deployments(request_kwargs)
        if excluded:
            await self._attempt_reported(ctx)
            excluded -= ctx.again
        by_id = {_deployment_id(d): d for d in candidates}
        if ctx.no_retry is not None:
            # LiteLLM retries 401/403 on multi-deployment groups and its retry loop re-invokes the strategy after
            # a KeyConnect 429/503 refusal; the gateway retries only a provider 401, 429 or 5xx (3.22)
            raise ctx.no_retry
        ctx.failover = ctx.failover or bool(excluded)
        ctx.model = model
        for _ in range(RACE_TRIES):
            now = await self.now_ms()
            try:
                decision = await self._decide(ctx, model, by_id, now, frozenset(excluded))
            except LedgerUnavailable as e:
                decision = self._decide_degraded(ctx, model, by_id, now, str(e), frozenset(excluded))
            if decision.refusal is not None:
                if decision.refresh and decision.refusal.code == "keyconnect_no_room" and not ctx.refresh_waited:
                    # no other source can take it: wait for the refresh just asked for instead of refusing the
                    # first request after an idle spell (subscription-accounts "no other source")
                    ctx.refresh_waited = True
                    if not ctx.degraded and await self._await_refresh(decision.refresh, model):
                        # `/model/update` rebuilt LiteLLM's deployments: the ones read above carry the old token
                        router = _router()
                        candidates = list(router.registry().deployments(model) or []) if router is not None else []
                        by_id = {_deployment_id(d): d for d in candidates}
                        continue
                rf = decision.refusal
                # a retry after a provider 401 that finds no other account answers the provider's 401 (6.23);
                # every serving account refused the model: the provider's own refusal, not keyconnect_no_room
                # an account was asked and failed: its own error says more than keyconnect_no_room
                ctx.no_retry = (
                    ctx.unauthorized
                    or self._provider_refusal(ctx, now)
                    or (await self._last_error(ctx, rf.retry_after_s) if rf.code == "keyconnect_no_room" else None)
                    or failure.refusal(rf.status, rf.code, rf.message, rf.retry_after_s)
                )
                raise ctx.no_retry
            choice = decision.choice
            assert choice is not None
            if reason := await self._base_refused(by_id[choice.account.deployment_id]):
                ctx.no_retry = failure.refusal(502, "keyconnect_base_refused", f"Provider address refused: {reason}")
                raise ctx.no_retry
            try:
                if not ctx.degraded:
                    await self._commit(ctx, choice, now)
            except RoomTaken:
                continue  # concurrent holds took the room this decision saw: decide again on a fresh view (7.52)
            ctx.choice = choice
            ctx.asked.add(choice.account.account_id)
            ctx.failed, ctx.reported = None, False
            break
        else:
            msg = "No account with room serves this model for you"
            ctx.no_retry = failure.refusal(429, "keyconnect_no_room", msg, routing.DEFAULT_RETRY_AFTER_S)
            raise ctx.no_retry
        ctx.route_ms += (time.perf_counter() - t0) * 1000
        log.debug("keyconnect: routed in %.1f ms", ctx.route_ms)
        return by_id[choice.account.deployment_id]

    async def _base_refused(self, dep: dict[str, Any]) -> str | None:
        """A user-entered endpoint is re-resolved and re-checked before each request (DNS rebinding)."""
        names = (dep.get("model_info") or {}).get("kc_user_urls") or []
        if not names:
            return None
        params = dep.get("litellm_params") or {}
        get = params.get if isinstance(params, dict) else lambda k: getattr(params, k, None)
        with contextlib.suppress(Exception):
            raw = await self.r.get(keys.cfg_base_hosts())
            self.base_hosts = [str(h) for h in json.loads(raw)] if raw else []
        for name in names:
            if (url := get(name)) and (why := await basehost.check(str(url), self.base_hosts)):
                return why
        return None

    async def _decide(
        self, ctx: Ctx, model: str, by_id: dict[str, dict[str, Any]], now: int, excluded: frozenset[str]
    ) -> routing.Decision:
        deployments = set(by_id)
        caller = await state.load_caller(self.r, ctx.user_id)
        self._check_caller(caller)
        assert caller is not None
        ctx.group_id = caller.group_id
        snap = await state.load(self.r, caller, model, deployments, ctx.key_hash, ctx.conv, now)
        snap = _with_prices(snap, by_id)
        ctx.pinned = ctx.pinned or snap.pin_account is not None
        decision = routing.decide(snap, model, deployments, now, excluded=excluded)
        if decision.refusal is not None and decision.refusal.code == "keyconnect_no_room":
            ctx.model_refusal = routing.model_refused(snap, model, deployments, frozenset(ctx.refused_deps), now)
        if decision.drop_pin and snap.pin_account and decision.choice is not None:
            await self.ledger.unpin(ctx.key_hash, ctx.conv, snap.pin_account)
        for account_id in decision.refresh:
            await self._ask_refresh(account_id, now, "expired")
        return decision

    def _decide_degraded(
        self, ctx: Ctx, model: str, by_id: dict[str, dict[str, Any]], now: int, why: str, excluded: frozenset[str]
    ) -> routing.Decision:
        log.warning("keyconnect: redis-kc unavailable (%s); shared sources disabled, own accounts only", why)
        ctx.degraded = True
        snap = self.copy.snapshot(ctx.user_id)
        if snap is None:
            raise failure.refusal(503, "keyconnect_routing_unavailable", "KeyConnect routing is unavailable")
        self._check_caller(self.copy.users.get(ctx.user_id))
        ctx.group_id = snap.group_id
        return routing.decide(_with_prices(snap, by_id), model, set(by_id), now, degraded=True, excluded=excluded)

    @staticmethod
    def _check_caller(caller: state.Caller | None) -> None:
        if caller is None or not caller.enabled:
            raise failure.refusal(403, "keyconnect_forbidden", "This key does not belong to an active KeyConnect user")
        if caller.group_state != "one" or not caller.group_id:
            raise failure.refusal(
                403,
                "keyconnect_group_required",
                "You need an invite to join KeyConnect. Ask a group admin for an invite link.",
            )

    async def _commit(self, ctx: Ctx, choice: routing.Choice, now: int) -> None:
        a = choice.account
        slack = routing.hold_slack(choice, ctx.user_id, now)
        try:
            await self.ledger.reserve(
                ctx.call_id,
                a.account_id,
                ctx.user_id,
                choice.lane,
                choice.amount,
                a.unit,
                now,
                base_held=quota.held(a),
                slack=slack,
                user_cap=routing.slot_cap(choice, ctx.user_id, now),
            )
            await self.ledger.pin(ctx.key_hash, ctx.conv, a.account_id, ctx.model, now)
            if choice.lane == routing.SPARE:
                k = keys.active(account_id=a.account_id)
                p = self.r.pipeline(transaction=False)
                p.zadd(k, {ctx.user_id: now})
                p.zremrangebyscore(k, "-inf", now - quota.ACTIVE_MS)
                await p.execute()
        except LedgerUnavailable:
            log.warning("keyconnect: reservation not written (redis-kc unavailable)")
            return
        if ctx.heartbeat is None:
            ctx.heartbeat = asyncio.get_running_loop().create_task(self._heartbeat(ctx))

    async def _heartbeat(self, ctx: Ctx) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_EVERY_S)
            if ctx.choice is not None:
                with contextlib.suppress(Exception):
                    await self.ledger.heartbeat(ctx.call_id, ctx.choice.account.account_id, await self.now_ms())

    async def _observe_headers(self, account_id: str, resp: Any, now: int, weighted: float) -> None:
        """Passive quota (7.1): rate-limit headers of a successful answer -> window snapshot + `window` signal."""
        kind = await self.r.hget(keys.account(account_id=account_id), "quota_headers")
        if not kind:
            return
        for w in quota_headers.parse(kind, _provider_headers(resp), now):
            if await self.ledger.observe_window(
                account_id, w.window, w.used_pct, w.reset_ms, "header", now, w.length_s, weighted
            ):
                await self._signal(
                    Signal(
                        SignalKind.WINDOW,
                        account_id,
                        now,
                        window=w.window,
                        used_pct=w.used_pct,
                        reset_ms=w.reset_ms,
                        length_s=w.length_s,
                    )
                )

    async def _await_refresh(self, account_ids: list[str], model: str) -> bool:
        """True once one of the accounts is usable again on THIS replica: its LiteLLM deployment here carries the
        new token (`model_info.kc_token_expires`; `/model/update` rebuilds only the replica that served it, others
        sync later) and redis-kc has the new expiry the next decision reads. False after REFRESH_WAIT_S."""
        deadline = time.monotonic() + REFRESH_WAIT_S
        while time.monotonic() < deadline:
            await asyncio.sleep(REFRESH_POLL_S)
            now = await self.now_ms()
            router = _router()
            here = {_deployment_id(d): d for d in (router.registry().deployments(model) or [])} if router else {}
            for aid in account_ids:
                h = await self.r.hmget(keys.account(account_id=aid), "token_expires_ms", "deployment_id")
                d = here.get(str(h[1] or ""))
                local = int((d or {}).get("model_info", {}).get("kc_token_expires") or 0)
                if h[0] and int(h[0]) > now and local > now:
                    return True
        return False

    async def _ask_refresh(self, account_id: str, now: int, reason: str) -> bool:
        """At most one refresh ask per account per 60 s (SET NX EX 60), sent on the signal stream."""
        if not await self.r.set(keys.refresh_requested(account_id=account_id), str(now), nx=True, ex=REFRESH_ASK_TTL_S):
            return False
        await self._signal(Signal(SignalKind.REFRESH, account_id, now, reason=reason))
        return True

    async def actual_cost(
        self,
        account_id: str,
        request_id: str,
        usd: float,
        gift_id: str | None = None,
        now: int | None = None,
        shared_group: str | None = None,
    ) -> bool:
        """The provider reported a settled request's actual cost: it replaces the list price in the rolling spend
        (quota "Dollar gating uses list price in flight"); an `actual_cost` signal lets keyconnect-api update the
        request's `request_events` row. False when nothing changed (no settled spend, or
        already this cost)."""
        if not await self.ledger.actual_cost(request_id, account_id, gift_id, usd, shared_group):
            return False
        ts = now if now is not None else await self.now_ms()
        await self._signal(Signal(SignalKind.ACTUAL_COST, account_id, ts, request_id=request_id, cost_actual_usd=usd))
        return True

    async def _signal(self, s: Signal) -> None:
        await self.r.xadd(SIGNAL_STREAM, s.to_fields(), minid=s.ts_ms - STREAM_RETENTION_MS, approximate=True)

    # ------------------------------------------------------------------ failures
    async def async_post_call_failure_deployment_hook(self, request_data, exception, call_type, fallback_depth=None):
        """Per failed deployment call (also each retried attempt): provider-origin cooldowns and refresh asks."""
        with contextlib.suppress(Exception):
            await self._deployment_failure(exception, request_data or {})
        return None

    async def _deployment_failure(self, exception: BaseException, request_data: dict[str, Any]) -> None:
        dep = getattr(exception, "failed_deployment_id", None) or _called_deployment(request_data)
        shared = getattr(exception, "litellm_response_headers", None)
        failure.scrub(exception, _key_of(dep))
        failure.take_retry_after(exception, shared)
        now = await self.now_ms()
        f = failure.classify(exception, now, dep)
        ctx = self.ctx.get(str(request_data.get("litellm_call_id") or ""))
        if ctx is not None and dep:
            if ctx.reported:  # LiteLLM reports a translated call twice: the inner call, then the route's
                return
            ctx.reported = True
        if ctx is not None and dep and f.origin is not Origin.GATEWAY:
            ctx.failed = (exception, f)
        if f.origin is not Origin.PROVIDER or not dep:
            return
        if ctx is not None and failure.dropped(exception) and str(dep) not in ctx.again:
            ctx.again.add(str(dep))
            return
        account_id = await self.r.get(keys.deployment_account(deployment_id=str(dep)))
        if account_id and f.cooldown == "429":  # a Claude subscription may have refused just this model
            kind = await self.r.hget(keys.account(account_id=account_id), "quota_headers")
            f = failure.classify(exception, now, dep, kind)
        if ctx is not None and not failure.retryable(f):
            ctx.no_retry = exception
        if ctx is not None and f.refresh:
            ctx.unauthorized = exception
        if not account_id:
            return
        if f.cooldown == "model":
            model = (ctx.model if ctx else "") or _model_group(request_data)
            if ctx is not None:
                ctx.model_refused = exception
                ctx.refused_deps.add(str(dep))
            log.warning(
                "keyconnect: provider refused model account=%s model=%s status=%d type=%s message=%r",
                account_id,
                model,
                f.http_status,
                f.provider_type,
                f.provider_message,
            )
            if model:
                retry_ms = max(0, f.reset_ms - now) if f.reset_ms else 0
                await self.ledger.cooldown_model(
                    account_id, now, model, retry_ms, f.http_status, f.provider_type, f.provider_message
                )
            return
        if f.cooldown:
            failure.check_reset(account_id, f.reset_ms, now)
            await self._cooldown(account_id, now, f.cooldown, f.reset_ms)
        if f.refresh:
            await self._ask_refresh(account_id, now, "401")

    async def _opens_in_s(self, ctx: Ctx) -> int | None:
        """Seconds until the first account this request asked opens again (for its model); None: one is open."""
        opens: list[int] = []
        with contextlib.suppress(Exception):
            for a in ctx.asked:
                whole = await self.r.hget(keys.cooldown(account_id=a), "until_ms")
                model = await self.r.hget(keys.cooldown_model(account_id=a), ctx.model)
                opens.append(max(int(whole or 0), int(json.loads(model)["until_ms"]) if model else 0))
            if opens and (left := min(opens) - await self.now_ms()) > 0:
                return max(1, -(-left // 1000))
        return None

    @staticmethod
    async def _attempt_reported(ctx: Ctx) -> None:
        """LiteLLM reports a failed attempt (deployment hook) while it already asks again."""
        for _ in range(20):
            if ctx.failed is not None or ctx.choice is None:
                return
            await asyncio.sleep(0.05)

    async def _last_error(self, ctx: Ctx, retry_after_s: int | None) -> BaseException | None:
        """The last provider error of this request, None when no account was asked. An account it closed says when the
        next one opens."""
        await self._attempt_reported(ctx)
        if ctx.failed is None:
            return None
        e, f = ctx.failed
        ctx.retry_after_s = retry_after_s if f.cooldown else None
        return failure.answer(e, f, openai=ctx.dialect is not Dialect.MESSAGES)

    def _provider_refusal(self, ctx: Ctx, now: int) -> BaseException | None:
        """Every serving account refused the model: this request's provider error, else the stored one (a
        request inside the per-model cooldown) with Retry-After = the earliest end."""
        r = ctx.model_refusal
        if r is None:
            return None
        if r.get("status") and int(r["until_ms"]) > now:
            ctx.retry_after_s = max(1, -(-(int(r["until_ms"]) - now) // 1000))
        e = ctx.model_refused or self._stored_refusal(ctx, r, now)
        if ctx.dialect is not Dialect.MESSAGES:
            return e
        # a Messages client gets a Retry-After only with LiteLLM's own error type
        return failure.answer(e, failure.classify(e, now, "?"), openai=False)

    @staticmethod
    def _stored_refusal(ctx: Ctx, r: dict[str, Any], now: int) -> BaseException:
        import httpx
        import litellm

        body = json.dumps(
            {"type": "error", "error": {"type": r["type"], "message": r["message"]}}, separators=(",", ":")
        )
        retry_after = str(max(1, -(-(int(r["until_ms"]) - now) // 1000)))
        status, text = int(r["status"]), f"AnthropicException - {body}"
        resp = httpx.Response(status, headers={"retry-after": retry_after})
        e: BaseException = (
            litellm.RateLimitError(text, "anthropic", ctx.model, response=resp)
            if status == 429
            else litellm.APIError(status, text, "anthropic", ctx.model)
        )
        e.litellm_response_headers = {"retry-after": retry_after}  # type: ignore[attr-defined]
        e.failed_deployment_id = r.get("deployment_id")  # type: ignore[attr-defined]
        return e

    # ------------------------------------------------------------------ Claude Code compat
    async def async_pre_call_deployment_hook(self, kwargs, call_type):
        """After the strategy chose a deployment, before the call: Claude Code compat, then prompt caching
        (gateway-runtime "Prompt caching on every provider"). Neither ever blocks a request."""
        out, ctx = None, None
        try:
            ctx = self.ctx.get(_call_id_of(kwargs))
            ua = ctx.client_ua if ctx is not None else _client_ua(kwargs)
            out = claude_code.apply(kwargs, call_type, {"user-agent": ua}, await self._compat_settings())
        except Exception:
            log.warning("keyconnect: Claude Code compat skipped", exc_info=True)
        try:
            return prompt_cache.apply(out or kwargs, call_type) or out
        except Exception:
            log.warning("keyconnect: prompt caching skipped", exc_info=True)
            return out

    async def _short_names(self) -> dict[str, str]:
        """Short names set in the plugin's Models page (admin-plugin), re-read every `COMPAT_TTL_S`."""
        if time.monotonic() - self.short_read >= COMPAT_TTL_S:
            self.short_read = time.monotonic()
            try:
                raw = await self.r.get(keys.cfg_short_names())
                value = json.loads(raw) if raw else {}
                if isinstance(value, dict):
                    self.short_names = {str(k): str(v) for k, v in value.items() if "/" in str(v)}
            except ValueError as e:
                log.error("keyconnect: kc:cfg:short_names invalid, keeping the last names: %s", e)
            except Exception as e:  # redis-kc down: the last names
                log.warning("keyconnect: kc:cfg:short_names unreadable (%s)", type(e).__name__)
        return self.short_names

    async def _apply_timeouts(self, data: dict) -> None:
        """gateway-runtime "Admin timeouts applied per request" (design D28): a client's own timeouts are dropped, then
        the model's settings (a dated snapshot takes its alias's) become request values, which LiteLLM ranks above the
        route's deployment values and `router_settings`. The stream total cap (`STREAM_TOTAL_S`) stays in force."""
        for k in ("timeout", "stream_timeout", "request_timeout"):
            data.pop(k, None)
        model = str(data.get("model") or "")
        settings = await self._model_settings()
        dated = DATED.match(model)
        own = settings.get(model) or (settings.get(dated.group(1)) if dated else None) or {}
        for k in ("timeout", "stream_timeout"):
            if isinstance(own.get(k), int):
                data[k] = own[k]

    async def _model_settings(self) -> dict[str, dict]:
        """`kc:cfg:model_settings`, re-read every `COMPAT_TTL_S`; redis-kc down or a bad value keeps the last."""
        if time.monotonic() - self.model_settings_read >= COMPAT_TTL_S:
            self.model_settings_read = time.monotonic()
            try:
                raw = await self.r.get(keys.cfg_model_settings())
                value = json.loads(raw) if raw else {}
                if not isinstance(value, dict):
                    raise ValueError("not an object")
                self.model_settings = {str(k): v for k, v in value.items() if isinstance(v, dict)}
            except ValueError as e:
                log.error("keyconnect: kc:cfg:model_settings invalid, keeping the last settings: %s", e)
            except Exception as e:  # redis-kc down: the last settings
                log.warning("keyconnect: kc:cfg:model_settings unreadable (%s)", type(e).__name__)
        return self.model_settings

    async def _compat_settings(self) -> claude_code.Settings:
        if time.monotonic() - self.compat_read >= COMPAT_TTL_S:
            self.compat_read = time.monotonic()
            try:
                raw = await self.r.get(keys.cfg_compat())
                self.compat = claude_code.parse(raw) if raw else claude_code.Settings()
            except (ValueError, TypeError) as e:
                log.error("keyconnect: kc:cfg:compat invalid, keeping the last settings: %s", e)
            except Exception as e:  # redis-kc down: the last settings
                log.warning("keyconnect: kc:cfg:compat unreadable (%s)", type(e).__name__)
        return self.compat

    async def _cooldown(self, account_id: str, now: int, reason: str, reset_ms: int) -> None:
        until = await self.ledger.cooldown(account_id, now, reason, reset_ms)
        h = await self.r.hgetall(keys.cooldown(account_id=account_id))
        await self._signal(
            Signal(
                SignalKind.COOLDOWN,
                account_id,
                now,
                reason=reason,
                until_ms=until,
                streak_429=int(h.get("streak_429", 0)),
                streak_5xx=int(h.get("streak_5xx", 0)),
            )
        )

    async def async_post_call_failure_hook(
        self, request_data, original_exception, user_api_key_dict, traceback_str=None
    ):
        ctx = self.ctx.get(str((request_data or {}).get("litellm_call_id") or ""))
        # the deployment hook cleaned a copy; LiteLLM answers with this one
        choice = ctx.choice if ctx is not None else None
        failure.scrub(original_exception, _key_of(choice.account.deployment_id) if choice is not None else "")
        # added last: LiteLLM's retry loop would sleep out a Retry-After below a minute
        if ctx is not None and (wait := ctx.retry_after_s or await self._opens_in_s(ctx)):
            if isinstance(headers := getattr(original_exception, "headers", None), dict):
                headers.setdefault("retry-after", str(wait))  # a Messages client gets only these
            request_data[RETRY_AFTER] = wait  # for the headers hook, which runs next
        if ctx is None or ctx.empty:
            return None
        f = failure.classify(original_exception)
        with contextlib.suppress(Exception):
            await self._finish(ctx, settle=None, f=f)
        return None

    # ------------------------------------------------------------------ success and output guard
    def _note_unrepresentable(self, request_data: Any, obj: Any) -> None:
        ctx = self.ctx.get(_call_id_of(request_data))
        if ctx is None or ctx.call_id in self.dropped:
            return
        item_type = guard.unrepresentable(obj, ctx.dialect)
        if item_type is not None:
            # kept apart from the context: a fast stream can be logged (and its context gone) before the client's
            # iterator hook starts
            self.dropped[ctx.call_id] = (item_type, ctx.dialect, ctx.started, True)
            log.warning("unrepresentable output item: call=%s type=%s", ctx.call_id, item_type)

    def _note_unmapped(self, ctx: Ctx, raw: Any) -> None:
        if ctx.dialect == Dialect.MESSAGES and not (isinstance(raw, dict) and "candidates" in raw):
            return  # a /v1/messages client on Anthropic is passed through natively: every block reaches it
        if ctx.call_id not in self.dropped and (item_type := guard.unmapped_upstream(raw)) is not None:
            self.dropped[ctx.call_id] = (item_type, ctx.dialect, ctx.started, False)
            log.warning("unmapped upstream block: call=%s type=%s", ctx.call_id, item_type)

    def log_post_api_call(self, kwargs, response_obj, start_time, end_time):
        """Raw provider data for the chat-translated providers (Anthropic, Gemini; architecture.md section 5):
        the answer body as text, or the stream parser LiteLLM calls once per raw event (wrapped here, the stream has
        not started yet)."""
        ctx = self.ctx.get(str((kwargs or {}).get("litellm_call_id") or ""))
        if ctx is None:
            return
        raw = kwargs.get("original_response")
        if isinstance(raw, str) and raw.startswith("{"):
            with contextlib.suppress(ValueError):
                self._note_unmapped(ctx, json.loads(raw))
        elif callable(parse := getattr(raw, "chunk_parser", None)):

            def chunk_parser(chunk: Any, _parse: Any = parse) -> Any:
                self._note_unmapped(ctx, chunk)
                return _parse(chunk)

            raw.chunk_parser = chunk_parser

    async def async_post_call_streaming_deployment_hook(self, request_data, response_chunk, call_type):
        self._note_unrepresentable(request_data, response_chunk)
        return None

    async def async_post_call_success_deployment_hook(self, request_data, response, call_type):
        self._note_unrepresentable(request_data, response)
        return None

    def _check_unrepresentable(self, call_id: str) -> None:
        if (d := self.dropped.get(call_id)) is not None:
            raise guard.unrepresentable_refusal(d[0], d[1], d[3])

    async def async_post_call_success_hook(self, data, user_api_key_dict, response):
        self._check_unrepresentable(str(data.get("litellm_call_id") or ""))
        if guard.is_empty(response):
            ctx = self.ctx.get(str(data.get("litellm_call_id") or ""))
            if ctx is not None:
                ctx.empty = True
            raise failure.refusal(502, guard.EMPTY_OUTPUT, guard.EMPTY_MESSAGE)
        return response

    async def async_post_call_response_headers_hook(
        self, data, user_api_key_dict, response, request_headers=None, litellm_call_info=None
    ):
        if response is None and (data or {}).get(RETRY_AFTER):  # a provider error that closed the account
            return {"retry-after": str(data[RETRY_AFTER])}
        return ratelimit_headers.forward(data, response) or None

    async def async_post_call_streaming_iterator_hook(
        self, user_api_key_dict, response, request_data
    ) -> AsyncGenerator[Any]:
        cid = str((request_data or {}).get("litellm_call_id") or "")
        ctx = self.ctx.get(cid)
        watch = guard.StreamWatch()
        started = ctx.started if ctx is not None else time.time()
        it = response.__aiter__()
        try:
            while True:
                try:
                    left = max(STREAM_TOTAL_S - (time.time() - started), 0.001)
                    chunk = await asyncio.wait_for(it.__anext__(), timeout=left)
                except StopAsyncIteration:
                    self._check_unrepresentable(cid)
                    break
                except TimeoutError:
                    if watch.terminal:  # the provider finished inside the limit; only the iterator's end is late
                        break
                    # 600 s total (cooldown rules): a provider timeout, the account backs off
                    if ctx is not None and ctx.choice is not None and not ctx.finished:
                        with contextlib.suppress(Exception):
                            await self._cooldown(ctx.choice.account.account_id, await self.now_ms(), "timeout", 0)
                            f = failure.Failure(Origin.PROVIDER, StatusClass.PROVIDER_ERROR, 408, "timeout", "timeout")
                            await self._finish(ctx, settle=None, f=f)
                    raise failure.stream_timeout(STREAM_TOTAL_S) from None
                if ctx is not None and ctx.first_byte is None:
                    ctx.first_byte = time.time()
                ended = watch.observe(chunk)
                if watch.terminal:  # never end the answer as complete after a dropped item (4.19)
                    self._check_unrepresentable(cid)
                if ended:
                    if ctx is not None:
                        ctx.empty = True
                    raise failure.refusal(502, guard.EMPTY_OUTPUT, guard.EMPTY_MESSAGE)
                yield chunk
        except Exception as e:
            if ctx is not None and ctx.choice is not None:
                failure.scrub(e, _key_of(ctx.choice.account.deployment_id))
            if ctx is not None and not ctx.empty and not ctx.finished:
                with contextlib.suppress(Exception):
                    await self._finish(ctx, settle=None, f=failure.classify(e))
            raise
        finally:
            if ctx is not None and not watch.terminal and not ctx.finished:
                # client disconnect or a mid-stream error: release now, do not wait for the 10-minute expiry
                await self._finish_detached(ctx)

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        ctx = self.ctx.get(str(kwargs.get("litellm_call_id") or ""))
        if ctx is None or ctx.finished:
            return
        with contextlib.suppress(Exception):
            if ctx.call_id in self.dropped:
                f = failure.Failure(Origin.GATEWAY, StatusClass.GATEWAY_REFUSAL, 502, guard.UNREPRESENTABLE)
                await self._finish(ctx, settle=None, f=f)
                return
            if ctx.empty or guard.is_empty(response_obj):
                f = failure.Failure(Origin.GATEWAY, StatusClass.GATEWAY_REFUSAL, 502, guard.EMPTY_OUTPUT)
                if ctx.choice is not None:
                    await self._signal(
                        Signal(
                            SignalKind.EMPTY_OUTPUT,
                            ctx.choice.account.account_id,
                            await self.now_ms(),
                            request_id=ctx.call_id,
                        )
                    )
                await self._finish(ctx, settle=None, f=f)
                return
            await self._finish(ctx, settle=(kwargs, response_obj), f=None)

    # ------------------------------------------------------------------ settle / release + request event
    async def _finish_detached(self, ctx: Ctx) -> None:
        """Release in a task of its own: on a client disconnect LiteLLM cancels the task consuming the stream, and a
        release awaited there would be cancelled half-way (reservation left to the 10-minute expiry, no event)."""
        task = asyncio.get_running_loop().create_task(self._finish(ctx, settle=None, f=None))
        self._finishing.add(task)
        task.add_done_callback(self._finished)
        with contextlib.suppress(BaseException):  # a cancelled consumer stops waiting; the task still runs
            await asyncio.shield(task)

    def _finished(self, task: asyncio.Task) -> None:
        self._finishing.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.warning("request finish failed", exc_info=task.exception())

    async def _finish(self, ctx: Ctx, settle: tuple[dict[str, Any], Any] | None, f: failure.Failure | None) -> None:
        if ctx.finished:
            return
        ctx.finished = True
        if ctx.heartbeat is not None:
            ctx.heartbeat.cancel()
        if ctx.deadline is not None:
            ctx.deadline.cancel()
        self.ctx.pop(ctx.call_id, None)
        now = await self.now_ms()
        ev = self._event(ctx, now)
        choice = ctx.choice
        if settle is not None and choice is not None:
            ev = await self._settle(ctx, choice, settle[0], settle[1], now, ev)
        else:
            if choice is not None and not ctx.degraded:
                await self.ledger.release(ctx.call_id, choice.account.account_id)
            if f is not None:
                ev.update(
                    status_class=f.status_class, origin=f.origin, http_status=f.http_status, error_type=f.error_type
                )
            else:
                ev.update(status_class=StatusClass.REQUEST_ERROR, http_status=499, error_type="client_disconnect")
            if (
                f is not None
                and f.origin is Origin.GATEWAY
                and f.error_type not in (guard.EMPTY_OUTPUT, guard.UNREPRESENTABLE)
            ):
                ev.update(source=Source.NONE, account_id=None, deployment_id=None)
        event = RequestEvent(**ev)
        await self.r.xadd(REQUEST_STREAM, event.to_fields(), minid=now - STREAM_RETENTION_MS, approximate=True)

    def _event(self, ctx: Ctx, now: int) -> dict[str, Any]:
        c = ctx.choice
        return dict(
            request_id=ctx.call_id,
            ts_ms=int(ctx.started * 1000),
            user_id=ctx.user_id,
            group_id=ctx.group_id,
            model=ctx.model,
            dialect=ctx.dialect,
            status_class=StatusClass.SUCCESS,
            key_hash=ctx.key_hash,
            account_id=c.account.account_id if c else None,
            deployment_id=c.account.deployment_id if c else None,
            provider_family=c.account.family if c else None,
            source=c.source if c else Source.NONE,
            gift_id=c.gift_id if c else None,
            gift_giver_id=c.account.owner if c and c.gift_id else None,
            pinned=ctx.pinned,
            streamed=ctx.streamed,
            failover=ctx.failover,
            sticky=bool(c and c.sticky),
            latency_ms=now - int(ctx.started * 1000),
            ttft_ms=int((ctx.first_byte - ctx.started) * 1000) if ctx.first_byte else None,
            route_ms=round(ctx.route_ms, 3) if ctx.route_ms else None,
        )

    async def _settle(
        self, ctx: Ctx, choice: routing.Choice, kwargs: dict[str, Any], resp: Any, now: int, ev: dict[str, Any]
    ) -> dict[str, Any]:
        a = choice.account
        usage = _usage(resp)
        cost = float(kwargs.get("response_cost") or 0.0)
        if a.price is not None:  # entered for this server: counts for every model on it, also a free one
            cost, guess, actual = usage["input"] * a.price[0] + usage["output"] * a.price[1], None, None
        else:
            guess, actual = estimate_cost(ctx.model, usage), _actual_cost(resp)
        if guess is not None:
            cost = guess
            ev["cost_estimate"] = True
        weighted = _weighted(ctx.model, usage, cost, a.price)
        rate = min(a.windows, key=lambda w: w.length_s).rate if a.windows else None
        pct = quota.attribute_pct(weighted, rate) if a.unit == "pct" else None
        req = a.request_pct(ctx.model)
        if req is not None:  # request plans: the model's multiplier of the allowance, not tokens
            pct = req[0]
            ev["window_estimate"] = req[1]
            if req[1]:
                log.warning("keyconnect: no request multiplier for model %s, counted at the highest", ctx.model)
        ev.update(
            input_tokens=usage["input"],
            output_tokens=usage["output"],
            cache_read_tokens=usage["cache_read"],
            cost_list_usd=cost,
            cost_actual_usd=actual,
            window_pct=pct,
        )
        if ctx.degraded:
            return ev
        spent = cost if actual is None else actual  # list price until the provider reports the actual cost
        by_lane = choice.lane == "own" or choice.gift_id or choice.shared_group is not None  # shared: per group
        field_name = choice.lane if by_lane else f"spare:{ctx.user_id}"
        settled = await self.ledger.settle(
            ctx.call_id,
            a.account_id,
            ctx.user_id,
            ctx.model,
            choice.gift_id,
            now,
            pct or 0.0,
            spent,
            weighted,
            cost,
            shared_group=choice.shared_group,
            lane_field=field_name,
        )
        if pct and settled != 2:  # 2: attributed with the settle (account without quota headers)
            p = self.r.pipeline(transaction=False)
            for w in a.windows:
                k = keys.attribution(account_id=a.account_id, window=w.name, reset_ms=str(w.reset_ms))
                p.hincrbyfloat(k, field_name, pct)
                p.expire(k, keys.SPECS["attribution"].ttl_s or 0)
            await p.execute()
        await self._observe_headers(a.account_id, resp, now, weighted)
        if await self.ledger.cooldown_clear(a.account_id, now):
            await self._signal(Signal(SignalKind.COOLDOWN, a.account_id, now, until_ms=0, streak_429=0, streak_5xx=0))
        rid = _get(resp, "id")
        if ctx.dialect is Dialect.RESPONSES and rid:
            ttl = keys.SPECS["pin_response"].ttl_s
            p = self.r.pipeline(transaction=False)
            answer = _answer_id(rid)
            p.set(keys.pin_response(response_id=answer), ctx.conv, ex=ttl)
            p.set(keys.pin_response_group(response_id=answer), ctx.group_id, ex=ttl)
            await p.execute()
        return ev


def _call_id_of(request_data: Any) -> str:
    """The proxy request's call id in deployment-hook data (top level, or `litellm_params` of a Responses stream)."""
    if not isinstance(request_data, dict):
        return ""
    params = request_data.get("litellm_params")
    nested = params.get("litellm_call_id") if isinstance(params, dict) else None
    return str(request_data.get("litellm_call_id") or nested or "")


def _client_ua(data: Any) -> str:
    h = ((data or {}).get("proxy_server_request") or {}).get("headers") or {}
    return next((str(v) for k, v in h.items() if str(k).lower() == "user-agent"), "")


def _model_group(request_data: dict[str, Any]) -> str:
    for bucket in ("metadata", "litellm_metadata"):
        if group := (request_data.get(bucket) or {}).get("model_group"):
            return str(group)
    return ""


def _provider_headers(resp: Any) -> dict[str, str]:
    """Raw provider headers LiteLLM returns as `llm_provider-<name>` in `_hidden_params.additional_headers`."""
    hp = _get(resp, "_hidden_params") or {}
    h = (hp.get("additional_headers") if isinstance(hp, dict) else None) or {}
    p = "llm_provider-"
    return {str(k)[len(p) :]: str(v) for k, v in h.items() if str(k).lower().startswith(p)}


def _get(obj: Any, name: str) -> Any:
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


def _with_prices(snap: state.Snapshot, by_id: dict[str, dict[str, Any]]) -> state.Snapshot:
    """The accounts whose deployment carries a price a person entered (own server; LiteLLM's custom price params)."""
    for i, a in snap.accounts.items():
        params = (by_id.get(a.deployment_id) or {}).get("litellm_params") or {}
        p_in, p_out = params.get("input_cost_per_token"), params.get("output_cost_per_token")
        if p_in is not None and p_out is not None:
            snap.accounts[i] = replace(a, price=(float(p_in), float(p_out)))
    return snap


def _weighted(model: str, usage: dict[str, int], cost_usd: float, entered: tuple[float, float] | None = None) -> float:
    """Price-weighted tokens: the list cost in units of the model's input price, else plain tokens."""
    import litellm

    info = litellm.model_cost.get(model) or litellm.model_cost.get(model.split("/", 1)[-1]) or {}
    price = entered[0] if entered else float(info.get("input_cost_per_token") or 0)
    if cost_usd > 0 and price > 0:
        return cost_usd / price
    return float(usage["input"] + usage["output"] + usage["cache_read"])


OWN_PRICE = "kc-acct-"  # LiteLLM keeps a deployment's custom price under its id: it prices no other account


def _priced(info: Any) -> bool:
    return isinstance(info, dict) and isinstance(info.get("input_cost_per_token"), int | float)


@dataclass
class _MapIndex:
    """What the per-request paths need from the served map, built once per loaded map (routing latency budget: a
    scan of the ~15k entries per request was the plugin's largest CPU cost). Rebuilt when LiteLLM replaces the map
    (reload) or its size changes (`register_model` adding a key); a price edited in place on another entry counts
    from the next rebuild."""

    served: Any = None
    size: int = -1
    prefixed: dict[str, list[str]] = field(default_factory=dict)  # bare id -> provider-prefixed keys
    top: dict[str, dict[str, Any]] = field(default_factory=dict)  # litellm_provider -> highest input price entry
    top_any: dict[str, Any] | None = None


_INDEX = _MapIndex()


def _map_index() -> _MapIndex:
    import litellm

    served = litellm.model_cost
    if _INDEX.served is not served or _INDEX.size != len(served):
        prefixed: dict[str, list[str]] = {}
        top: dict[str, dict[str, Any]] = {}
        top_any: dict[str, Any] | None = None
        for k, v in served.items():
            if "/" in k:
                prefixed.setdefault(k.split("/", 1)[1], []).append(k)
            if not _priced(v) or k.startswith(OWN_PRICE):
                continue
            price = float(v["input_cost_per_token"])
            fam = v.get("litellm_provider")
            if fam not in top or price > float(top[fam]["input_cost_per_token"]):
                top[fam] = v
            if top_any is None or price > float(top_any["input_cost_per_token"]):
                top_any = v
        _INDEX.served, _INDEX.size, _INDEX.prefixed, _INDEX.top, _INDEX.top_any = (
            served,
            len(served),
            prefixed,
            top,
            top_any,
        )
    return _INDEX


def estimate_cost(model: str, usage: dict[str, int]) -> float | None:
    """Unknown model price (usage-kpis, D3): None when the served map prices the model ($0 = free is a price), else
    the cost at the highest-priced sibling of the same provider family, or the highest price of any family when the
    family has no priced model (a safe over-count, flagged estimate)."""
    import litellm

    bare = model.split("/", 1)[-1]
    if _priced(litellm.model_cost.get(model)) or _priced(litellm.model_cost.get(bare)):
        return None
    family = model.split("/", 1)[0] if "/" in model else ""
    index = _map_index()
    top = (index.top.get(family) if family else None) or index.top_any
    if top is None:
        return None
    p_in = float(top["input_cost_per_token"])
    p_out = float(top.get("output_cost_per_token") or 0.0)
    p_cache = float(top.get("cache_read_input_token_cost") or p_in)
    cached = min(usage["cache_read"], usage["input"])  # input tokens include the cached ones: count them once
    return (usage["input"] - cached) * p_in + cached * p_cache + usage["output"] * p_out


PROXY_HOP_HEADERS = frozenset({"x-forwarded-for", "x-forwarded-proto", "x-forwarded-host", "x-real-ip"})


def _answer_id(response_id: Any) -> str:
    """The provider's own id of an answer, under which it is recorded and looked up. LiteLLM wraps ids once or twice,
    and the hooks see an answer wrapped or not, by provider."""
    from litellm.proxy.hooks.responses_id_security import decrypted_response_id
    from litellm.responses.utils import ResponsesAPIRequestUtils

    decode = ResponsesAPIRequestUtils.decode_previous_response_id_to_original_previous_response_id
    return str(decode(decrypted_response_id(str(response_id))))


def _set_session(data: dict[str, Any], conv: str, key_hash: str) -> None:
    """gateway-runtime "LiteLLM gets the conversation id": LiteLLM hands `litellm_session_id` to the providers that
    want one (`litellm_core_utils/provider_affinity.py`). It ignores an id marked as its own invention, so the mark
    goes; the rest of the metadata is the client's on Chat Completions and stays."""
    data["litellm_session_id"] = convkey.session_id(conv, key_hash)
    for name in convkey.METADATA:
        if isinstance(data.get(name), dict):
            data[name].pop(convkey.GENERATED, None)


# LiteLLM turns these body fields into headers of the provider request: on a shared account a member could pick the
# owner's organization or account. A client's real headers are the way (D1: `x-*` and `anthropic-beta` are forwarded).
HEADER_FIELDS = ("extra_headers", "provider_affinity_header", "organization")


def _check_client_headers(data: dict[str, Any]) -> None:
    sent = [name for name in HEADER_FIELDS if data.get(name)]
    # LiteLLM fills `provider_specific_header` itself (Claude Code's headers) and notes whether the client had sent it
    if "provider_specific_header" in ((data.get("proxy_server_request") or {}).get("credential_fields") or ()):
        sent.append("provider_specific_header")
    if sent:
        msg = f"{sent[0]} is not allowed in a request body. Send the header with the request."
        raise failure.refusal(400, "keyconnect_bad_request", msg)


def _drop_proxy_hops(data: dict[str, Any]) -> None:
    """D1: the client's own headers reach the provider (LiteLLM `forward_client_headers_to_llm_api` forwards x-* and
    anthropic-beta); the X-Forwarded-* headers Caddy adds are KeyConnect's, not the client's: never forwarded."""
    h = data.get("headers")
    if isinstance(h, dict):
        data["headers"] = {k: v for k, v in h.items() if str(k).lower() not in PROXY_HOP_HEADERS}


@functools.lru_cache(maxsize=4096)
def _litellm_params_of(provider: str, model: str, responses: bool) -> frozenset[str] | None:
    """The OpenAI params LiteLLM takes for a model, None when it can't say; `responses`: also over the provider's own
    Responses API, which some have (xAI)."""
    import litellm
    from litellm.utils import ProviderConfigManager

    try:
        params = set(litellm.get_supported_openai_params(model, provider) or ())
        if responses:
            native = ProviderConfigManager.get_provider_responses_api_config(litellm.LlmProviders(provider), model)
            params |= set(native.get_supported_openai_params(model) if native else ())
    except Exception:
        return None
    return frozenset(params) or None


def _asks_for_thinking(data: dict[str, Any]) -> bool:
    """In any dialect; LiteLLM's bridges turn each of them into `reasoning_effort`."""
    return any(data.get(k) for k in ("reasoning_effort", "reasoning", "thinking", "output_config"))


def _fit_params(data: dict[str, Any]) -> None:
    """Two fields every pi request has, for the providers outside the capability table. LiteLLM refuses the request
    when its list for the model lacks one, although its own model map says the model thinks. The thinking level goes to
    the provider, which knows; a cache key it has no use for is only a hint (the conversation id is sent anyway)."""
    model, router = str(data.get("model") or ""), _router()
    if router is None or "/" not in model:
        return
    responses = dialect_of(data) is Dialect.RESPONSES
    for d in router.registry().deployments(model) or []:
        params = d.get("litellm_params") or {}
        provider, _, name = str(params.get("model") or "").partition("/")
        name = name.replace("*", model.split("/", 1)[1])
        known = _litellm_params_of(str(params.get("custom_llm_provider") or provider), name, responses)
        if known is None:
            continue
        if "prompt_cache_key" not in known:
            data.pop("prompt_cache_key", None)
        allowed = list(data.get("allowed_openai_params") or [])
        if "reasoning_effort" not in known and "reasoning_effort" not in allowed and _asks_for_thinking(data):
            data["allowed_openai_params"] = [*allowed, "reasoning_effort"]


def _allow_code_assist_params(data: dict[str, Any]) -> None:
    """A model group served by Google AI Pro accounts (`kc_gemini_code_assist`) takes Gemini's own params."""
    router = _router()
    model = str(data.get("model") or "")
    if router is None or not model:
        return
    for d in router.registry().deployments(model) or []:
        target = str((d.get("litellm_params") or {}).get("model") or "")
        if target.startswith(f"{gemini_code_assist.PROVIDER}/"):
            allowed = list(data.get("allowed_openai_params") or [])
            extra = gemini_code_assist.openai_params(target.split("/", 1)[1])
            data["allowed_openai_params"] = allowed + [p for p in extra if p not in allowed]
            return


# LiteLLM runs these MCP tools itself (`litellm_proxy[/mcp/<server>]`, or a `.../mcp/<server>` URL it serves) with
# the caller's key: its MCP servers are for realm admins on the admin host only (edge-route-contract).
GATEWAY_MCP_URL = re.compile(r"^litellm_proxy(/|$)|^https?://.+/mcp/[^/]+/?$")
GATEWAY_MCP_REFUSED = "MCP tools run by the gateway are for admins only"


def _check_gateway_mcp(data: dict[str, Any]) -> None:
    for tool in data.get("tools") or []:
        if isinstance(tool, dict) and tool.get("type") == "mcp":
            if GATEWAY_MCP_URL.match(str(tool.get("server_url") or "").strip()):
                raise failure.refusal(400, "keyconnect_bad_request", GATEWAY_MCP_REFUSED)


def _check_input(data: dict[str, Any]) -> None:
    """No silent drops: input types against the capability table (400 naming the type), then the ignorable-fields
    allowlist (after the conversation key read `prompt_cache_key`). MCP tools LiteLLM would run are refused first."""
    _check_gateway_mcp(data)
    family, dialect = _family_of(str(data.get("model") or "")), dialect_of(data)
    if family is None:
        _fit_params(data)
        return
    try:
        capabilities.check(data, dialect, family)
    except capabilities.Unsupported as e:
        raise failure.refusal(400, "keyconnect_bad_request", str(e)) from None
    capabilities.apply_ignorable(data, dialect, family)


def _family_of(model: str) -> str | None:
    """Capability family: the model prefix when the table knows it, else the LiteLLM provider of the model group's
    deployments (`anthropic/...`, `chatgpt/...`); None when neither is known."""
    prefix = model.split("/", 1)[0] if "/" in model else ""
    if prefix in capabilities.CONTENT:
        return prefix
    router = _router()
    deps = list(router.registry().deployments(model) or []) if router is not None and model else []
    for d in deps:
        provider = str((d.get("litellm_params") or {}).get("model") or "").split("/", 1)[0]
        if provider in capabilities.LITELLM_FAMILY:
            return capabilities.LITELLM_FAMILY[provider]
    return None


def _families() -> set[str] | None:
    """Provider families KeyConnect serves: the prefixes of the router's model groups (`anthropic/*`, ...)."""
    router = _router()
    if router is None:
        return None
    return {n.split("/", 1)[0] for n in router.registry().names() if "/" in n}


def bare_to_prefixed(model: str, families: set[str] | None = None) -> str:
    """Bare model ids (gateway-runtime): the alias set is the served catalog's provider-prefixed ids of the
    provider families KeyConnect serves (all when `families` is None); a bare id one family lists is routed
    prefixed, an ambiguous one is a 404 naming the candidates, an unknown one is left unchanged."""
    if "/" in model:
        return model
    known = [k for k in _map_index().prefixed.get(model, ()) if families is None or k.split("/", 1)[0] in families]
    found = aliases.resolve(model, known)
    if isinstance(found, str):
        return found
    if len(found) > 1:
        raise failure.refusal(
            404, "keyconnect_model_ambiguous", f"Several providers have {model}; use one of: {', '.join(found)}"
        )
    return model


def _actual_cost(resp: Any) -> float | None:
    """The provider's actual cost when the answer reports it (`usage.cost`, e.g. OpenRouter), else None."""
    v = _get(_get(resp, "usage"), "cost")
    return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None


def _usage(resp: Any) -> dict[str, int]:
    """Input, output and cached input tokens. Cached (one figure for every provider, D5 of change
    prompt-caching-all-providers): `prompt_tokens_details` / `input_tokens_details.cached_tokens` (LiteLLM maps
    Anthropic, DeepSeek and Gemini there), else Anthropic's `cache_read_input_tokens`, DeepSeek's
    `prompt_cache_hit_tokens`, Kimi's top-level `cached_tokens`."""
    u = _get(resp, "usage")
    if u is None:
        return {"input": 0, "output": 0, "cache_read": 0}

    def n(*names: str) -> int:
        for name in names:
            v = _get(u, name)
            if isinstance(v, int | float):
                return int(v)
        return 0

    details = _get(u, "prompt_tokens_details") or _get(u, "input_tokens_details")
    cached = int(_get(details, "cached_tokens") or 0) if details is not None else 0
    return {
        "input": n("prompt_tokens", "input_tokens"),
        "output": n("completion_tokens", "output_tokens"),
        "cache_read": cached or n("cache_read_input_tokens", "prompt_cache_hit_tokens", "cached_tokens"),
    }


def check_served_map() -> str | None:
    """Inside the proxy (config load imports this module): the loaded map must be the served one, else raise so
    LiteLLM does not boot (3.42). Compose starts LiteLLM only after model-map-init and a healthy keyconnect-api,
    which serves a map built from the image's base even before the first models.dev download."""
    if "litellm.proxy.proxy_server" not in sys.modules:
        return None
    import litellm

    try:
        version = servedmap.check(litellm.model_cost)
    except servedmap.ServedMapMissing as e:
        log.error("%s; LiteLLM will not start", e)
        raise
    log.info("served model map %s", version)
    return version


check_served_map()
proxy_handler_instance = KeyConnectHandler()
proxy_handler_instance.start()
