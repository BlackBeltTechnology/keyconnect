"""Wall clock used by KeyConnect code (plugin and keyconnect-api).

With `KEYCONNECT_TEST_CLOCK=1` the clock adds an offset (ms) read from the `redis-kc` key
`kc:test:clock_offset_ms`, so L2 tests can move time on every service at once. Never set in production.
"""

import os
import time

OFFSET_KEY = "kc:test:clock_offset_ms"


def now(redis_client=None) -> float:
    """Current time in seconds. `redis_client` (sync redis.Redis) is needed only under the test clock."""
    if os.environ.get("KEYCONNECT_TEST_CLOCK") == "1" and redis_client is not None:
        offset = redis_client.get(OFFSET_KEY)
        if offset is not None:
            return time.time() + int(offset) / 1000
    return time.time()
