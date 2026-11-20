"""WP-gateway L1 fixtures: a fresh database per test (schema at head) on the shared
Postgres of server/conftest.py."""

import pytest
from keyconnect_api.db import async_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


@pytest.fixture
async def sessions(pg_url):
    aengine = create_async_engine(async_url(pg_url))
    yield async_sessionmaker(aengine, expire_on_commit=False)
    await aengine.dispose()
