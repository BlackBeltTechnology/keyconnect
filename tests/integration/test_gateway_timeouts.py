"""L2: provider timeouts and long-open requests in real time (gateway-runtime "Cooldown rules": 120 s to the first
byte of a stream, 600 s per stream, timeout -> 30 s back-off; quota "Reservations expire": renewal every 2 min while
open, release on disconnect). The LiteLLM timeouts are wall-clock (httpx, asyncio), so the test clock cannot
compress them: one module fixture starts every scenario in its own thread (own group, user and account) and the
tests then assert one scenario each. The whole module takes about 10.5 min.
"""

import threading
import time
import uuid

import httpx
import pytest
import redis
from kcfixtures import Fake, KcWorld
from kcstack import LITELLM, REDIS_KC_PORT

URL = LITELLM["a"]


def chunk(model: str, content: str | None = None, finish: bool = False) -> dict:
    """One chat-completions SSE chunk; no content = a keepalive that carries no tokens."""
    delta = {"content": content} if content else {}
    c: dict = {"index": 0, "delta": delta}
    data = {"id": "chatcmpl-to", "object": "chat.completion.chunk", "created": 1, "model": model, "choices": [c]}
    if finish:
        c["finish_reason"] = "stop"
        data["usage"] = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    return {"data": data}


def sse_until(model: str, end_s: int, every_s: int, tokens: bool = True) -> list[dict]:
    """A stream sending an event every `every_s` seconds and ending (finish chunk + [DONE]) at `end_s`."""
    events, t = [chunk(model, "a" if tokens else None)], 0
    while t + every_s < end_s:
        events += [{"sleep_ms": every_s * 1000}, chunk(model, "a" if tokens else None)]
        t += every_s
    return [*events, {"sleep_ms": (end_s - t) * 1000}, chunk(model, None, finish=True), {"data": "[DONE]"}]


class Scenario:
    """One request on its own account; a watcher samples the reservation and the account's cooldown each second."""

    def __init__(self, world: KcWorld, fake: Fake, name: str, rule: dict, stream: bool, disconnect_s: float = 0):
        group = f"g-{name}"
        self.user = world.user(name, group)
        self.acct = world.account(name.upper(), world.id(f"o-{name}"), group)
        self.key = world.key(self.user)
        self.rid = f"kc-to-{name}-{uuid.uuid4().hex[:8]}"
        fake.set(self.acct, **rule)
        self.world, self.stream, self.disconnect_s = world, stream, disconnect_s
        self.r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT, decode_responses=True)
        self.status = 0
        self.body = ""
        self.error: Exception | None = None
        self.end_s = 0.0
        self.end_ms = 0
        self.cool: dict = {}
        self.samples: list[tuple[float, str | None]] = []  # (elapsed s, heartbeat_ms or None if no reservation)
        self.done = threading.Event()

    def start(self) -> None:
        self.t0 = time.monotonic()
        threading.Thread(target=self._request, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    def elapsed(self) -> float:
        return time.monotonic() - self.t0

    def _request(self) -> None:
        body = {"model": self.world.model, "messages": [{"role": "user", "content": "hi"}], "stream": self.stream}
        headers = {"Authorization": f"Bearer {self.key}", "x-litellm-call-id": self.rid}
        try:
            with httpx.stream("POST", f"{URL}/v1/chat/completions", headers=headers, json=body, timeout=700) as r:
                self.status = r.status_code
                for line in r.iter_lines():
                    self.body += line + "\n"
                    if self.disconnect_s and self.elapsed() >= self.disconnect_s:
                        break  # leaving the context manager closes the connection: a client disconnect
        except Exception as e:
            self.error = e
        self.end_s, self.end_ms = self.elapsed(), self.world.now_ms()
        self.cool = self.r.hgetall(f"kc:cool:{self.acct}")
        self.done.set()

    def _watch(self) -> None:
        while self.elapsed() < 660:
            self.samples.append((self.elapsed(), self.r.hget(f"kc:resv:{self.rid}", "heartbeat_ms")))
            time.sleep(1)

    def wait(self, timeout: float = 700) -> "Scenario":
        assert self.done.wait(timeout), f"request still open after {timeout} s"
        return self

    def held_at(self, at_s: float) -> str | None:
        """heartbeat_ms of the reservation at the last sample before `at_s` (None = no reservation)."""
        while self.elapsed() < at_s + 2:
            time.sleep(1)
        return [hb for t, hb in self.samples if t <= at_s][-1]

    def renewals(self, until_s: float) -> int:
        """Heartbeats after the reservation was made (each renewal rewrites heartbeat_ms)."""
        return len({hb for t, hb in self.samples if t <= until_s and hb}) - 1

    def backed_off(self) -> bool:
        return int(self.cool.get("until_ms") or 0) > self.end_ms


@pytest.fixture(scope="module")
def runs(master_key):
    admin = httpx.Client(base_url=URL, headers={"Authorization": f"Bearer {master_key}"}, timeout=30)
    world, fake = KcWorld(admin), Fake()
    fake.reset()
    m = "x"
    s = {
        # 3.60 (E1001): first byte after 119 s / 121 s (stream_timeout 120 s)
        "fb119": Scenario(world, fake, "fb119", {"delay_ms": 119_000, "times": 1}, stream=True),
        "fb121": Scenario(world, fake, "fb121", {"delay_ms": 121_000, "times": 1}, stream=True),
        # 3.61 (E1002): tokens every 10 s, stream ends at 599 s / 601 s (600 s total)
        "s599": Scenario(world, fake, "s599", {"sse": sse_until(m, 599, 10)}, stream=True),
        "s601": Scenario(world, fake, "s601", {"sse": sse_until(m, 601, 10)}, stream=True),
        # 7.26 (E254, adapted to the 600 s limit): keepalives only, no tokens
        "idle": Scenario(world, fake, "idle", {"sse": sse_until(m, 720, 30, tokens=False)}, stream=True),
        # 7.65 (X230): non-streaming answer held 9 min 30 s
        "hold": Scenario(world, fake, "hold", {"delay_ms": 570_000, "times": 1}, stream=False),
        # 7.63 (X214): client disconnects 30 s into a stream
        "gone": Scenario(world, fake, "gone", {"sse": sse_until(m, 590, 5)}, stream=True, disconnect_s=30),
    }
    for sc in s.values():
        sc.start()
    yield s
    for sc in s.values():
        sc.done.wait(5)
    fake.reset()
    world.close()
    admin.close()


def test_first_byte_after_119s_streams_without_back_off(runs):
    # 3.60 (E1001) 119 s
    sc = runs["fb119"].wait()
    assert sc.error is None, sc.error
    assert sc.status == 200
    assert "fake answer" in sc.body and "[DONE]" in sc.body
    assert sc.end_s > 118
    assert not sc.backed_off()


def test_first_byte_after_121s_is_a_timeout_with_30s_back_off(runs):
    # 3.60 (E1001) 121 s: the 120 s first-byte limit fires, the account backs off 30 s in redis-kc
    sc = runs["fb121"].wait()
    assert sc.cool.get("reason") == "timeout", sc.cool
    left = int(sc.cool["until_ms"]) - sc.end_ms
    assert 20_000 < left <= 30_000, (left, sc.end_s)


def test_stream_ending_at_599s_completes_without_back_off(runs):
    # 3.61 (E1002) 599 s
    sc = runs["s599"].wait()
    assert sc.error is None, sc.error
    assert sc.status == 200
    assert "[DONE]" in sc.body and '"error"' not in sc.body, sc.body[-500:]
    assert sc.end_s > 598
    assert not sc.backed_off()


def test_stream_ending_at_601s_is_aborted_at_600s(runs):
    # 3.61 (E1002) 601 s: aborted at 600 s, the client gets a stream error, the account backs off 30 s
    sc = runs["s601"].wait()
    assert sc.end_s < 605, sc.end_s  # client clock: includes routing before the provider's stream starts
    assert '"finish_reason":"stop"' not in sc.body
    assert '"error"' in sc.body or sc.error is not None, sc.body[-500:]
    assert "[DONE]" not in sc.body
    assert sc.cool.get("reason") == "timeout", sc.cool
    assert 25_000 < int(sc.cool["until_ms"]) - sc.end_ms <= 30_000


def test_open_stream_without_tokens_keeps_renewing_its_reservation(runs):
    # 7.26 (E254, adapted: G2's 600 s stream limit wins over the 12 min of the scenario): keepalives, no tokens;
    # at minute 9 the reservation is present with >= 4 renewals; at 600 s the stream is aborted and released
    sc = runs["idle"]
    assert sc.held_at(540) is not None
    assert sc.renewals(540) >= 4
    sc.wait()
    assert sc.end_s < 605, sc.end_s
    assert sc.error is not None or sc.status >= 400 or '"error"' in sc.body, (sc.status, sc.body[-300:])
    assert sc.cool.get("reason") == "timeout", sc.cool
    assert sc.held_at(sc.end_s + 3) is None


def test_non_streaming_answer_held_9m30s_keeps_its_reservation(runs):
    # 7.65 (X230): inspect at 9 min 20 s: present, >= 4 renewals
    sc = runs["hold"]
    assert sc.held_at(560) is not None
    assert sc.renewals(560) >= 4
    sc.wait()
    assert sc.error is None and sc.status == 200, (sc.error, sc.status)


def test_client_disconnect_releases_the_reservation_at_once(runs):
    # 7.63 (X214): disconnect 30 s into the stream; gone at once, still gone at 9 min (not the 10-min expiry)
    sc = runs["gone"].wait(60)
    assert sc.held_at(25) is not None
    assert sc.held_at(sc.end_s + 3) is None
    assert sc.held_at(540) is None
