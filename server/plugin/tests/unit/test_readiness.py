"""L1: gateway-runtime "Replica not ready without the ledger" (3.95 L1 half): the replica's readiness listener
answers 503 until its first in-memory copy is loaded from a ready redis-kc (`kc:mirror:ready` set), then 200."""

import asyncio

from keyconnect_plugin import readiness, state
from keyconnect_plugin.ledger import keys


async def _get(port: int, path: str = "/ready") -> tuple[int, str]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    await writer.drain()
    raw = (await reader.read()).decode()
    writer.close()
    head, _, body = raw.partition("\r\n\r\n")
    return int(head.split()[1]), body


async def test_copy_is_ready_only_after_a_load_from_a_ready_ledger(redis_kc, seed):
    copy = state.Copy()
    assert not copy.ready
    await seed.user(redis_kc, "ana", "platform")
    await copy.refresh(redis_kc)
    assert not copy.ready  # redis-kc reachable but not rehydrated (no kc:mirror:ready)
    await redis_kc.set(keys.mirror_ready(), "1")
    await copy.refresh(redis_kc)
    assert copy.ready and "ana" in copy.users


async def test_copy_retries_fast_until_the_first_load(redis_kc):
    """Cold start with redis-kc down: retried every 2 s (not every 30 s) until the first copy is loaded."""

    class Down:
        def __getattr__(self, name):
            raise ConnectionError("redis-kc down")

    copy = state.Copy()
    task = asyncio.create_task(copy.run(Down(), every_s=30, first_retry_s=0.01))  # type: ignore[arg-type]
    await asyncio.sleep(0.1)
    assert not copy.ready
    task.cancel()
    await redis_kc.set(keys.mirror_ready(), "1")
    task = asyncio.create_task(copy.run(redis_kc, every_s=30, first_retry_s=0.01))
    for _ in range(50):
        if copy.ready:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    assert copy.ready


async def test_listener_answers_503_then_200(redis_kc):
    copy = state.Copy()
    server = await readiness.serve(copy, 0, host="127.0.0.1")
    port = server.sockets[0].getsockname()[1]
    try:
        assert (await _get(port))[0] == 503
        await redis_kc.set(keys.mirror_ready(), "1")
        await copy.refresh(redis_kc)
        assert await _get(port) == (200, "ready\n")
        assert (await _get(port, "/v1/models"))[0] == 404  # nothing else is served here
    finally:
        server.close()


def test_start_outside_the_proxy_loop_starts_nothing():
    from keyconnect_plugin.hooks import KeyConnectHandler

    h = KeyConnectHandler()
    h.start()  # no running loop (tests, tools importing the module)
    assert h._copy_task is None and h._ready_task is None


async def test_start_in_the_proxy_loop_runs_copy_and_listener(monkeypatch, redis_kc):
    from keyconnect_plugin.hooks import KeyConnectHandler

    monkeypatch.setenv("KEYCONNECT_READY_PORT", "0")  # 0: no listener
    h = KeyConnectHandler()
    h._r = redis_kc
    h.start()
    assert h._copy_task is not None and h._ready_task is None
    h._copy_task.cancel()
    monkeypatch.setenv("KEYCONNECT_READY_PORT", "45991")
    h2 = KeyConnectHandler()
    h2._r = redis_kc
    h2.start()
    assert h2._ready_task is not None
    server = await h2._ready_task
    try:
        assert (await _get(45991))[0] == 503
    finally:
        server.close()
        h2._copy_task.cancel()


async def test_ready_only_while_the_litellm_port_answers():
    """A loaded copy is not enough: until LiteLLM's own port accepts connections (its startup can finish after
    the plugin's listener is up) the replica is not ready, else compose `--wait` and Caddy send traffic early."""
    copy = state.Copy()
    copy.ready = True
    app = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    app_port = app.sockets[0].getsockname()[1]
    server = await readiness.serve(copy, 0, host="127.0.0.1", app_port=app_port)
    port = server.sockets[0].getsockname()[1]
    try:
        assert await _get(port) == (200, "ready\n")
        app.close()
        await app.wait_closed()
        assert (await _get(port))[0] == 503
    finally:
        server.close()
