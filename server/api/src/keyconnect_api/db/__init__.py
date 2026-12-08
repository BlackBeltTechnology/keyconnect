"""KeyConnect database: models (`models`), Alembic migrations (`migrations/`), runner (`migrate`).

`KEYCONNECT_DATABASE_URL` is a plain `postgresql://` URL; jobs use psycopg (sync), the app asyncpg. The URL is
the operator's, passed on whole (modular-server-deployment): libpq parameters such as `sslmode`, `sslrootcert`,
`sslcert`, `sslkey` work for both drivers (`async_engine` hands asyncpg the URL itself, because SQLAlchemy would
pass them to `asyncpg.connect` as unknown keywords).
"""

from typing import Any

_SCHEMES = ("postgresql+psycopg://", "postgresql+asyncpg://", "postgresql://", "postgres://")


def _with_driver(url: str, driver: str) -> str:
    for scheme in _SCHEMES:
        if url.startswith(scheme):
            return f"postgresql+{driver}://" + url[len(scheme) :]
    raise ValueError("KEYCONNECT_DATABASE_URL must be a postgresql:// URL")


def sync_url(url: str) -> str:
    return _with_driver(url, "psycopg")


def async_url(url: str) -> str:
    return _with_driver(url, "asyncpg")


def async_engine(url: str, **kw: Any) -> Any:
    """Async SQLAlchemy engine on asyncpg; asyncpg parses the operator's URL itself (TLS parameters included)."""
    import asyncpg
    from sqlalchemy.ext.asyncio import create_async_engine

    dsn = "postgresql://" + async_url(url).split("://", 1)[1]
    return create_async_engine("postgresql+asyncpg://", async_creator=lambda: asyncpg.connect(dsn), **kw)
