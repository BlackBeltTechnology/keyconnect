"""KeyConnect database: models (`models`), Alembic migrations (`migrations/`), runner (`migrate`).

`KEYCONNECT_DATABASE_URL` is a plain `postgresql://` URL; jobs use psycopg (sync), the app asyncpg.
"""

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
