"""Request-body guard (security review 14.2 M2): caps every request body (1 MB; `POST /v1/messages/count_tokens`
32 MB, as Caddy) and authenticates API-key `/v1` routes before any byte of the body is read or parsed.

Behind Caddy (which refuses a declared length over the same caps) this is defence in depth for chunked bodies and
for callers on the compose network. The body is read here up to the cap and replayed to the app, so a body over
the cap gets 413 before a handler runs (FastAPI would turn an error raised while reading into a 400).
"""

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .. import keyauth
from ..errors import KeyConnectError, handle, too_large

MB = 1024 * 1024
DEFAULT_CAP = MB
CAPS = {"/v1/messages/count_tokens": 32 * MB}
NO_BODY = frozenset({"GET", "HEAD", "OPTIONS"})


class RequestGuard:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in NO_BODY:
            await self.app(scope, receive, send)
            return
        cap = CAPS.get(scope["path"], DEFAULT_CAP)
        request = Request(scope)
        try:
            declared = request.headers.get("content-length")
            if declared is not None and (not declared.isdigit() or int(declared) > cap):
                raise too_large()
            if scope["path"].startswith("/v1/"):
                await keyauth.api_key_principal(request)  # memoised: the route's dependency reuses it
            body = await self._read(receive, cap)
        except KeyConnectError as e:
            await (await handle(request, e))(scope, receive, send)
            return
        if body is None:  # client went away
            return
        sent = False

        async def replay() -> Message:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    @staticmethod
    async def _read(receive: Receive, cap: int) -> bytes | None:
        chunks, size = [], 0
        while True:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return None
            chunk = msg.get("body", b"")
            size += len(chunk)
            if size > cap:
                raise too_large()
            chunks.append(chunk)
            if not msg.get("more_body", False):
                return b"".join(chunks)
