"""HTTP surface of keyconnect-api, one router per area; `create_app` mounts `ROUTERS` before the web client.

Route classes (web-security): oidc login `/api/web/auth/*`, browser `/api/web/*`, desktop `/api/app/*`,
model `/v1/*`, logout token `/api/keycloak/backchannel-logout`, internal `/internal/*`, downloads
`/downloads/*`, public `/healthz`, `/api/public/config`, `/api/public/stream-check`, device sign-in
`/api/device/{start,poll}`, `/updates/*` and static assets; plugin `/kc-plugin/api/*` (LiteLLM admin host only).
"""

from . import app, count_tokens, device, internal_authz, kpi, models_v1, plugin, public, releases, web, web_auth

ROUTERS = [
    public.router,
    releases.router,
    web_auth.router,
    web.router,
    device.router,
    kpi.router,
    app.router,
    models_v1.router,
    count_tokens.router,
    internal_authz.router,
    plugin.router,
    plugin.ui_router,
]
