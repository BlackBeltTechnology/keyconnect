"""HTTP surface of keyconnect-api, one router per area; `create_app` mounts `ROUTERS` before the web client.

Route classes (web-security): oidc login `/api/web/auth/*`, browser `/api/web/*`, desktop `/api/app/*`,
model `/v1/*`, logout token `/api/keycloak/backchannel-logout`, internal `/internal/*`, downloads
`/downloads/*`, public `/healthz`, `/api/public/config`, `/api/public/stream-check`, `/updates/*` and static assets.
"""

from . import app, count_tokens, internal_authz, keycloak_events, kpi, models_v1, public, releases, web, web_auth

ROUTERS = [
    public.router,
    releases.router,
    web_auth.router,
    web.router,
    kpi.router,
    app.router,
    models_v1.router,
    count_tokens.router,
    keycloak_events.router,
    internal_authz.router,
]
