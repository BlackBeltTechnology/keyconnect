"""Process wiring of identity: one `Sync` and one `MembershipService` per keyconnect-api process, from settings.

`start()` rehydrates the redis-kc mirror from the membership records (gateway readiness waits for
`kc:mirror:ready`), then runs the 5-minute reconcile in the background (pending effects, keys, seats, LiteLLM
drift; no Keycloak sync); `stop()` cancels it. Call both from the app lifespan.
"""

import asyncio
import contextlib
import logging
from typing import cast

from keyconnect_plugin.ledger import client as ledger_client

from .. import settings as settings_mod
from ..litellm_admin.client import LiteLLM
from . import mirror, store
from .membership import Hook, MembershipService
from .sync import Sync

log = logging.getLogger("keyconnect.identity")
_state: dict[str, object] = {}


def get() -> Sync:
    sync = _state.get("sync")
    if sync is None:
        s = settings_mod.load()
        ll = LiteLLM(s.litellm_url, s.require("litellm_master_key"))
        sync = Sync(ll, ledger_client.connect(s.redis_url, timeout_s=5), store.sessions())
        _state["sync"] = sync
    return cast(Sync, sync)


async def _end_sessions(user_id: str) -> None:
    """Default suspension hook: web/gate sessions and desktop offline sessions end (security layer, D5)."""
    from ..security import devices, runtime

    await devices.end_user(runtime.get(), user_id)


def membership() -> MembershipService:
    """A membership service on the installed `Sync` (built lazily: a plain sign-in needs no LiteLLM)."""
    made = _state.get("sync")
    hook = cast(Hook, _state.get("end_sessions") or _end_sessions)
    if isinstance(made, Sync):
        return MembershipService(made, hook)
    return MembershipService(get, hook, store.sessions())


def set_sync(sync: Sync | None, end_sessions: Hook | None = None) -> None:
    """Tests: install a prepared `Sync` (or clear it); `membership()` uses it."""
    _state.pop("end_sessions", None)
    if sync is None:
        _state.pop("sync", None)
    else:
        _state["sync"] = sync
        if end_sessions is not None:
            _state["end_sessions"] = end_sessions


def set_end_sessions(hook: Hook) -> None:
    """Suspension ends web and desktop sessions (security layer installs it at start)."""
    _state["end_sessions"] = hook


async def start() -> None:
    sync = get()
    async with sync.sessions() as session:
        n = await mirror.rehydrate(sync.redis, session)
    log.info("membership mirror rehydrated: %d users", n)


async def reconcile_start(interval_s: float = 300) -> None:
    """After the settings file: a refused start (`seed.SeedError`) never logs an unrelated failed reconcile."""
    _state["task"] = asyncio.create_task(get().run_forever(interval_s), name="membership-reconcile")


async def stop() -> None:
    task = _state.pop("task", None)
    if isinstance(task, asyncio.Task):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
