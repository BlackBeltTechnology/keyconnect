"""Background services run by the app lifespan (shared hook, docs/architecture.md section 3).

A WP registers `register(name, start, stop)` at import of `SERVICES` below; `start` runs at startup in
registration order, `stop` in reverse at shutdown. Skipped entirely when KEYCONNECT_DATABASE_URL is
unset (unit tests, OpenAPI export).
"""

import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import settings

log = logging.getLogger("keyconnect.services")
Hook = Callable[[], Awaitable[None]]
_registry: list[tuple[str, Hook, Hook]] = []


def register(name: str, start: Hook, stop: Hook) -> None:
    if all(n != name for n, _, _ in _registry):
        _registry.append((name, start, stop))


def _register_all() -> None:
    """One line per WP service (append-only)."""
    from .db import migrate  # WP-release: rollback guard first, so a refused version starts nothing

    register("rollback-guard", migrate.guard_start, migrate.guard_stop)
    from .identity import service as identity  # WP-sync

    register("identity", identity.start, identity.stop)
    from . import keyauth  # WP-gateway

    register("key-cache-bust", keyauth.start, keyauth.stop)
    from .catalog import runtime as catalog  # WP-gateway

    register("catalog", catalog.start, catalog.stop)
    from .kpi import service as kpi  # WP-kpi

    register("kpi", kpi.start, kpi.stop)
    from .accounts import runner as accounts  # WP-accounts

    register("accounts", accounts.start, accounts.stop)
    from . import seed  # settings file of a new server: after the providers are known

    register("seed", seed.start, seed.stop)
    register("reconcile", identity.reconcile_start, identity.stop)
    from .sharing import service as sharing  # WP-sharing

    register("sharing", sharing.start, sharing.stop)
    from .security import alerts  # WP-websec

    register("alerts", alerts.start, alerts.stop)
    from .gateway import signals  # signal-stream dispatcher (WP-accounts built, shared; after handler registration)

    register("signals", signals.start, signals.stop)
    from .gateway import durable  # WP-gateway: cooldown/empty-output handlers, rehydration after a redis-kc restart

    register("ledger-rehydrate", durable.start, durable.stop)
    from .gateway import compat  # Claude Code compat settings: config file -> redis-kc `kc:cfg:compat`

    register("compat-mirror", compat.start, compat.stop)
    from .plugin import health as plugin_health  # admin plugin Health page: background checks every 30 s

    register("plugin-health", plugin_health.start, plugin_health.stop)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = settings.load()
    if not s.database_url:  # no deployment: unit tests run the app without services
        yield
        return
    # a deployment with an address unset fails at start, naming it (no compose-name fallback)
    if missing := settings.missing_addresses(s):
        raise settings.MissingSetting(f"required address not set: {', '.join(missing)}")
    _register_all()
    from .seed import SeedError

    started: list[tuple[str, Hook]] = []
    try:
        try:
            for name, start, stop in _registry:
                await start()
                started.append((name, stop))
                log.info("service %s started", name)
            yield
        finally:
            for name, stop in reversed(started):
                try:
                    await stop()
                except Exception:
                    log.exception("service %s did not stop cleanly", name)
    except SeedError as e:  # the operator's mistake: the message is the last log line, not uvicorn's traceback
        log.error("ERROR:    %s", e)  # uvicorn's format
        os._exit(3)  # uvicorn's own code for a failed start
