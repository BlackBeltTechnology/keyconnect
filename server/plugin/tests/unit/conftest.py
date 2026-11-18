import fakeredis
import pytest
from keyconnect_plugin.ledger.ops import Ledger


@pytest.fixture
def redis_kc():
    """In-memory redis-kc with Lua (fakeredis + lupa)."""
    return fakeredis.FakeAsyncRedis(decode_responses=True)


@pytest.fixture
def ledger(redis_kc):
    return Ledger(redis_kc)
