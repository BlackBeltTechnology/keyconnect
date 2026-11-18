"""Signal-stream dispatcher (`gateway/signals.py`): handlers by kind, ack after success, unknown kinds stay pending."""

import fakeredis
import pytest
from keyconnect_api.gateway import signals
from keyconnect_plugin.events import CONSUMER_GROUP, SIGNAL_STREAM, Signal, SignalKind


@pytest.fixture
async def r():
    client = fakeredis.FakeAsyncRedis(decode_responses=True)
    yield client
    await client.aclose()


async def _add(r, **fields: str) -> str:
    return await r.xadd(SIGNAL_STREAM, {"v": "1", "ts_ms": "1", "account_id": "a1", **fields})


async def _pending(r) -> int:
    return int((await r.xpending(SIGNAL_STREAM, CONSUMER_GROUP))["pending"])


async def test_dispatches_by_kind_and_acks_after_success(r):
    seen: list[Signal] = []

    async def on_refresh(sig: Signal) -> None:
        seen.append(sig)

    d = signals.Dispatcher(r, name="t", handlers={"refresh": on_refresh})
    await d.setup()
    await _add(r, kind="refresh", reason="401")
    assert await d.step(block_ms=None) == 1
    assert [(s.kind, s.account_id, s.reason) for s in seen] == [(SignalKind.REFRESH, "a1", "401")]
    assert await _pending(r) == 0


async def test_unknown_kind_stays_pending_and_does_not_block_others(r):
    seen: list[str] = []

    async def on_refresh(sig: Signal) -> None:
        seen.append(sig.account_id)

    d = signals.Dispatcher(r, name="t", handlers={"refresh": on_refresh})
    await d.setup()
    await _add(r, kind="cooldown", until_ms="5")
    await _add(r, kind="refresh", reason="401")
    await d.step(block_ms=None)
    await d.step(block_ms=None)  # pending scan: the cooldown is skipped, not redelivered to a handler
    assert seen == ["a1"]
    assert await _pending(r) == 1
    d.handlers["cooldown"] = on_refresh  # a handler appears later: the kept entry is handled then
    await d.step(block_ms=None)
    await d.step(block_ms=None)
    assert seen == ["a1", "a1"]
    assert await _pending(r) == 0


async def test_failed_handler_is_retried(r):
    calls = 0

    async def flaky(sig: Signal) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("boom")

    d = signals.Dispatcher(r, name="t", handlers={"refresh": flaky})
    await d.setup()
    await _add(r, kind="refresh", reason="401")
    await d.step(block_ms=None)
    assert await _pending(r) == 1
    await d.step(block_ms=None)
    await d.step(block_ms=None)
    assert calls == 2 and await _pending(r) == 0


async def test_malformed_or_newer_message_is_logged_and_acked(r):
    async def never(sig: Signal) -> None:
        raise AssertionError("not called")

    d = signals.Dispatcher(r, name="t", handlers={"refresh": never})
    await d.setup()
    await r.xadd(SIGNAL_STREAM, {"v": "9", "kind": "refresh", "account_id": "a1", "ts_ms": "1"})
    await r.xadd(SIGNAL_STREAM, {"v": "1", "kind": "refresh", "account_id": "a1", "ts_ms": "x"})
    await d.step(block_ms=None)
    assert await _pending(r) == 0


def test_register_adds_to_the_process_registry():
    async def h(sig: Signal) -> None:
        return None

    signals.register("window", h)
    try:
        assert signals.Dispatcher(None).handlers["window"] is h  # type: ignore[arg-type]
    finally:
        signals.unregister("window")
