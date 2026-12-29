"""`publish`: a cache-bust or close-streams message survives one dead pooled connection (redis-kc restarted)."""

import pytest
from keyconnect_plugin.ledger import client
from redis.exceptions import ConnectionError as RedisConnectionError


class Flaky:
    def __init__(self, failures: int) -> None:
        self.failures, self.sent = failures, []

    async def publish(self, channel: str, payload: str) -> int:
        if self.failures:
            self.failures -= 1
            raise RedisConnectionError("Connection lost")
        self.sent.append((channel, payload))
        return 1


async def test_a_dead_connection_is_replaced_once():
    r = Flaky(1)
    await client.publish(r, "kc:chan:x", "{}")
    assert r.sent == [("kc:chan:x", "{}")]


async def test_redis_down_is_still_an_error():
    r = Flaky(2)
    with pytest.raises(RedisConnectionError):
        await client.publish(r, "kc:chan:x", "{}")
