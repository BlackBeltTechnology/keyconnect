"""Browser hardening headers on every keyconnect-api response (Keycloak keeps its own on `/auth`).

Strict CSP without inline script or style and `frame-ancestors 'none'` (the plugin page under `/kc-plugin/`: the
LiteLLM admin origin only), HSTS (preload only when the operator
sets `KEYCONNECT_HSTS_PRELOAD`), nosniff, `Referrer-Policy: no-referrer`, and `X-KeyConnect-API`.
Pure ASGI, so streamed responses (SSE) pass through untouched.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


PLUGIN_UI_PREFIX = "/kc-plugin/"  # the plugin page: framable by the LiteLLM admin origin only (admin-plugin)


def header_list(hsts_preload: bool, api_version: str, csp: str = CSP) -> list[tuple[bytes, bytes]]:
    hsts = "max-age=31536000; includeSubDomains" + ("; preload" if hsts_preload else "")
    return [
        (b"content-security-policy", csp.encode()),
        (b"strict-transport-security", hsts.encode()),
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"no-referrer"),
        (b"x-keyconnect-api", api_version.encode()),
    ]


class SecurityHeaders:
    def __init__(self, app: ASGIApp, hsts_preload: bool, api_version: str, plugin_frame_origin: str = ""):
        self.app = app
        self.headers = header_list(hsts_preload, api_version)
        framed = CSP.replace("frame-ancestors 'none'", f"frame-ancestors {plugin_frame_origin or 'none'}")
        self.plugin_headers = header_list(hsts_preload, api_version, framed)
        self.names = {name for name, _ in self.headers}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        plugin_ui = path.startswith(PLUGIN_UI_PREFIX) and not path.startswith(PLUGIN_UI_PREFIX + "api/")
        extra = self.plugin_headers if plugin_ui else self.headers

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                kept = [(k, v) for k, v in message.get("headers", []) if k.lower() not in self.names]
                message["headers"] = kept + extra
            await send(message)

        await self.app(scope, receive, wrapped)
