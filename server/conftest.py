"""L1 guard for every server test (plugin + api): no real network, ever.

A connection to anything but loopback or a unix socket and LiteLLM's `validate_environment` (it can start a
provider device login) fail the test; a DNS lookup of anything but `localhost` / an IP literal fails like an offline
machine (`socket.gaierror`). Unit tests talk to
in-process fakes (ASGI / mock transports), fakeredis and the throwaway Postgres on 127.0.0.1 only.

The whole `server` suite (api + plugin) shares ONE Postgres and ONE Redis container per pytest session (started
lazily by the first test that needs them, see `tests/support/kc_test_containers.py`). Isolation: a fresh database
per test (`pg_url`, cloned from a template migrated to head once) and a Redis DB index per test area (`redis_url`).
"""

import ipaddress
import pathlib
import secrets
import socket
import sys
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import kc_test_containers as kct
import pytest
import sqlalchemy as sa

PG_IMAGE = "postgres:18-alpine@sha256:b6972e1115a4ff8eba5d7f7d19184926d1e16d7d1136ae1e1a7ebf286da0f015"
PG_PASSWORD = secrets.token_hex(12)  # throwaway test container password, generated per run
REDIS_IMAGE = "redis:8-alpine@sha256:7958cfbb9d152f87dadfbc89f1b0b15938f0b81ff8982feb327476f4911935c3"
PG_TUNING = (
    "-c",
    "fsync=off",
    "-c",
    "synchronous_commit=off",
    "-c",
    "full_page_writes=off",
    "-c",
    "max_connections=300",
)
HEAD_TEMPLATE = "kc_head"

_connect, _connect_ex, _getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo


class NetworkInTest(RuntimeError):
    pass


class LookupInTest(socket.gaierror):
    """A DNS lookup answers like an offline machine (code that tolerates a failed lookup keeps working)."""


def _local_host(host: Any) -> bool:
    if host in (None, "", "localhost", b"localhost"):
        return True
    h = host.decode() if isinstance(host, bytes) else str(host)
    try:
        ipaddress.ip_address(h.split("%", 1)[0])
    except ValueError:
        return False
    return True


def _local_address(sock: socket.socket, address: Any) -> bool:
    if sock.family == getattr(socket, "AF_UNIX", None):
        return True
    try:
        return ipaddress.ip_address(str(address[0]).split("%", 1)[0]).is_loopback
    except (ValueError, TypeError, IndexError):
        return False


def _guard_connect(sock: socket.socket, address: Any) -> Any:
    if not _local_address(sock, address):
        raise NetworkInTest(f"unit tests may not open network connections: {address!r}")
    return _connect(sock, address)


def _guard_connect_ex(sock: socket.socket, address: Any) -> Any:
    if not _local_address(sock, address):
        raise NetworkInTest(f"unit tests may not open network connections: {address!r}")
    return _connect_ex(sock, address)


def _guard_getaddrinfo(host: Any, *a: Any, **k: Any) -> Any:
    if not _local_host(host):
        raise LookupInTest(socket.EAI_NONAME, f"unit tests may not resolve {host!r}")
    return _getaddrinfo(host, *a, **k)


def _no_validate_environment(*_a: Any, **_k: Any) -> Any:
    raise NetworkInTest("litellm.validate_environment is not allowed in tests (it can call a provider)")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _guard_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _guard_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", _guard_getaddrinfo)
    if "litellm" in sys.modules:
        monkeypatch.setattr(sys.modules["litellm"], "validate_environment", _no_validate_environment)


# ------------------------------------------------------------------ the one Postgres + one Redis of the session


@pytest.fixture(scope="session")
def _docker() -> Iterator[None]:
    if not kct.docker_ok():
        pytest.skip("docker not available")
    kct.reap_stale()
    yield
    kct.cleanup(kct.RUN_CLEANUP)  # both containers of this run


@pytest.fixture(scope="session")
def pg_base_url(_docker) -> str:
    """Admin URL (database `postgres`) of the session's shared Postgres. Create databases, never use it for data."""
    from keyconnect_api.db import sync_url

    port = kct.start("pg", PG_IMAGE, 5432, "postgres", *PG_TUNING, env=(f"POSTGRES_PASSWORD={PG_PASSWORD}",))
    url = f"postgresql://postgres:{PG_PASSWORD}@127.0.0.1:{port}/postgres"
    engine = sa.create_engine(sync_url(url))

    def ready() -> bool:
        try:
            with engine.connect() as c:
                c.execute(sa.text("select 1"))
            return True
        except sa.exc.OperationalError:
            return False

    kct.wait(ready, 60, "postgres")
    engine.dispose()
    return url


@pytest.fixture(scope="session")
def pg_db(pg_base_url) -> Iterator[Callable[..., str]]:
    """`pg_db(head=True)` -> URL of a new database: a clone of the head template, or empty (`head=False`)."""
    from keyconnect_api.db import migrate, sync_url

    admin = sa.create_engine(sync_url(pg_base_url), isolation_level="AUTOCOMMIT")
    root = pg_base_url.rsplit("/", 1)[0]
    template: list[str] = []

    def create(head: bool = True) -> str:
        if head and not template:
            with admin.connect() as c:
                c.execute(sa.text(f"create database {HEAD_TEMPLATE}"))
            migrate.upgrade_head(f"{root}/{HEAD_TEMPLATE}")
            with admin.connect() as c:
                c.execute(sa.text(f"alter database {HEAD_TEMPLATE} is_template true"))
            template.append(HEAD_TEMPLATE)
        db = f"t_{uuid.uuid4().hex[:10]}"
        with admin.connect() as c:
            c.execute(sa.text(f"create database {db} template {HEAD_TEMPLATE if head else 'template0'}"))
        return f"{root}/{db}"

    yield create
    admin.dispose()


@pytest.fixture
def pg_url(pg_db) -> str:
    """A fresh database per test, schema at head."""
    return pg_db()


@pytest.fixture(scope="session")
def _redis_base(_docker) -> str:
    import redis as sync_redis

    port = kct.start("redis", REDIS_IMAGE, 6379, "redis-server", "--save", "", "--appendonly", "no")

    def ready() -> bool:  # the port is published before redis accepts commands
        try:
            return bool(sync_redis.Redis(port=port, socket_timeout=2).ping())
        except sync_redis.exceptions.ConnectionError:
            return False

    kct.wait(ready, 30, "redis")
    return f"redis://127.0.0.1:{port}"


_redis_areas: dict[str, int] = {}


@pytest.fixture
def redis_url(_redis_base, request) -> str:
    """The session's shared Redis, one DB index per test area (the test file's directory)."""
    area = pathlib.Path(str(request.node.path)).parent.name
    index = _redis_areas.setdefault(area, len(_redis_areas))
    assert index < 16, "more test areas than Redis databases"
    return f"{_redis_base}/{index}"
