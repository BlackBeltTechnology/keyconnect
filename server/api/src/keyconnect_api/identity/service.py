"""Process wiring of the identity sync: one `Sync` per keyconnect-api process, built from settings.

`start()` rehydrates the redis-kc mirror from Postgres (gateway readiness waits for `kc:mirror:ready`),
then runs the 5-minute full sync in the background; `stop()` cancels it. Call both from the app lifespan.
"""

import asyncio
import contextlib
import logging
from typing import cast

from keyconnect_plugin.ledger import client as ledger_client

from .. import settings as settings_mod
from ..litellm_admin.client import LiteLLM
from . import mirror, store
from .keycloak import KeycloakAdmin
from .sync import Sync

log = logging.getLogger("keyconnect.identity")
_state: dict[str, object] = {}


def get() -> Sync:
    sync = _state.get("sync")
    if sync is None:
        s = settings_mod.load()
        kc = KeycloakAdmin(s.keycloak_url, s.keycloak_realm, s.sync_client_id, s.require("sync_client_secret"))
        ll = LiteLLM(s.litellm_url, s.require("litellm_master_key"))
        sync = Sync(kc, ll, ledger_client.connect(s.redis_url, timeout_s=5), store.sessions())
        _state["sync"] = sync
    return cast(Sync, sync)


def set_sync(sync: Sync | None) -> None:
    """Tests: install a prepared `Sync` (or clear it)."""
    if sync is None:
        _state.pop("sync", None)
    else:
        _state["sync"] = sync


async def start(interval_s: float = 300) -> None:
    sync = get()
    async with sync.sessions() as session:
        n = await mirror.rehydrate(sync.redis, session)
    log.info("membership mirror rehydrated: %d users", n)
    _state["task"] = asyncio.create_task(sync.run_forever(interval_s), name="membership-sync")


async def stop() -> None:
    task = _state.pop("task", None)
    if isinstance(task, asyncio.Task):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
