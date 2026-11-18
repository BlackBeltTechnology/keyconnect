"""TCP proxy in front of redis-kc that delays every answer (quota "Slow ledger counts as unavailable", X231).

Listens on :6379, forwards to `UPSTREAM` (default redis-kc:6379). Each chunk redis sends back is written to the
client `delay` ms after it arrived (order kept); the delay is read from /tmp/delay_ms (default 0), re-read every
50 ms, so a test switches it with `docker exec <proxy> sh -c 'echo 501 > /tmp/delay_ms'`. The connection handshake
(`CLIENT SETINFO` / `HELLO`, answered `+OK`) is not delayed: redis-py runs it under the 500 ms connect timeout, and
the scenario delays commands, not connection setup. Throwaway: run with
`docker run --rm` on the slot network, no volume.
"""

import asyncio
import os
import time

UP_HOST, UP_PORT = os.environ.get("UPSTREAM", "redis-kc:6379").split(":")
DELAY = {"ms": 0.0}


async def watch() -> None:
    while True:
        try:
            with open("/tmp/delay_ms") as f:
                DELAY["ms"] = float(f.read().strip() or 0)
        except (OSError, ValueError):
            pass
        await asyncio.sleep(0.05)


async def pipe(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, delayed: bool, handshake: dict[str, int]
) -> None:
    queue: asyncio.Queue = asyncio.Queue()

    async def send() -> None:
        while (item := await queue.get()) is not None:
            due, data = item
            await asyncio.sleep(max(0.0, due - time.monotonic()))
            writer.write(data)
            await writer.drain()
        writer.close()

    sender = asyncio.create_task(send())
    try:
        while data := await reader.read(65536):
            if not delayed:
                handshake["left"] += data.count(b"SETINFO") + data.count(b"HELLO")
                wait = 0.0
            elif handshake["left"] > 0:
                handshake["left"] = max(0, handshake["left"] - max(1, data.count(b"+OK\r\n")))
                wait = 0.0
            else:
                wait = DELAY["ms"] / 1000
            await queue.put((time.monotonic() + wait, data))
    except OSError:
        pass
    await queue.put(None)
    await sender


async def handle(client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
    try:
        up_r, up_w = await asyncio.open_connection(UP_HOST, int(UP_PORT))
    except OSError:
        client_w.close()
        return
    handshake = {"left": 0}
    await asyncio.gather(
        pipe(client_r, up_w, False, handshake), pipe(up_r, client_w, True, handshake), return_exceptions=True
    )


async def main() -> None:
    server = await asyncio.start_server(handle, "0.0.0.0", 6379)
    async with server:
        await asyncio.gather(watch(), server.serve_forever())


asyncio.run(main())
