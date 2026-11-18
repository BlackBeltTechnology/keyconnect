"""Browser hardening headers on every keyconnect-api response (Keycloak keeps its own on `/auth`).

Strict CSP without inline script or style and `frame-ancestors 'none'`, HSTS (preload only when the operator
sets `KEYCONNECT_HSTS_PRELOAD`), nosniff, `Referrer-Policy: no-referrer`, and `X-KeyConnect-API`.
Pure ASGI, so streamed responses (SSE) pass through untouched.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def header_list(hsts_preload: bool, api_version: str) -> list[tuple[bytes, bytes]]:
    hsts = "max-age=31536000; includeSubDomains" + ("; preload" if hsts_preload else "")
    return [
        (b"content-security-policy", CSP.encode()),
        (b"strict-transport-security", hsts.encode()),
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"no-referrer"),
        (b"x-keyconnect-api", api_version.encode()),
    ]


class SecurityHeaders:
    def __init__(self, app: ASGIApp, hsts_preload: bool, api_version: str):
        self.app = app
        self.headers = header_list(hsts_preload, api_version)
        self.names = {name for name, _ in self.headers}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                kept = [(k, v) for k, v in message.get("headers", []) if k.lower() not in self.names]
                message["headers"] = kept + self.headers
            await send(message)

        await self.app(scope, receive, wrapped)
