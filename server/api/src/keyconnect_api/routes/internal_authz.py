"""Internal: Caddy `forward_auth` for `gateway.<domain>` (litellm-admin, web-security; no Keycloak admin host).

Reads `X-Forwarded-Host`, `X-Forwarded-Uri`, `X-Forwarded-Method` and the host-scoped gate cookie. Answers
200 (Caddy copies `X-KeyConnect-User`), 302 to `/api/web/auth/gate/login` without a gate session, or 403
(not `keyconnect-admin`, seat beyond the first 5 on the gateway host: "LiteLLM admin seats are full",
blocked LiteLLM login paths, KeyConnect-owned LiteLLM writes (design D11), an edge that sent no
method or URI). Re-checks role and session against the membership store on every request and records the
request in `gate_access_log`. WP-websec.
"""

import logging
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import SQLAlchemyError

from .. import audit, auth
from ..db.models import GateAccessLog, User
from ..errors import ERROR_RESPONSES, Code, KeyConnectError, forbidden, unavailable
from ..litellm_admin import seats
from ..security import gate, runtime, sessions

router = APIRouter(tags=["internal"], responses=ERROR_RESPONSES)
USER_HEADER = "X-KeyConnect-User"
log = logging.getLogger("keyconnect.gate")


@router.get("/internal/authz", response_model=None)
async def authz(request: Request) -> Response:
    rt = runtime.get()
    s = rt.settings
    host = gate.admin_host(s, request.headers.get("x-forwarded-host"))
    if host is None:
        raise forbidden("Not an admin site")  # fail closed: the gate only ever admits the two admin hosts
    uri = request.headers.get("x-forwarded-uri")
    method = (request.headers.get("x-forwarded-method") or "").upper()
    if not uri or not method:  # fail closed: without them a write would pass as GET / (D11)
        log.error("gate refused on %s: the edge sent no X-Forwarded-Method or X-Forwarded-Uri", host)
        raise forbidden("The edge did not send the request method and path")
    path = uri.split("?", 1)[0]
    if gate.blocked_path(host, s, path):
        raise forbidden("Sign in to the admin site with your company account")
    if method == "GET" and uri == gate.OPEN_READ and host == s.admin_hosts[0]:
        return Response(status_code=200)
    sid = request.cookies.get(sessions.GATE_COOKIE)
    try:
        async with rt.db() as db:
            row = await sessions.load(rt, db, sid, "gate", host) if sid else None
            if row is None:
                login = f"{gate.admin_origin(s, host)}/api/web/auth/gate/login?rd={quote(uri, safe='')}"
                return RedirectResponse(login, 302)
            who = await auth.resolve(row.user_id, "gate", row.id_hash, db)
            if not who.is_admin:
                await sessions.revoke(rt, db, row)
                await db.commit()
                raise forbidden("Admin sites are for KeyConnect admins only")
            if not gate.second_factor(row.acr):  # level-1 session: only while the recorded second check is in period
                user = await db.get(User, who.user_id)
                if not gate.within_period(s, user.second_check_at if user else None, await rt.now()):
                    login = f"{gate.admin_origin(s, host)}/api/web/auth/gate/login?rd={quote(uri, safe='')}"
                    return RedirectResponse(login, 302)
            if host == s.admin_hosts[0] and not await seats.seated(db, who.user_id):
                log.warning("admin %s refused on %s: LiteLLM admin seats are full", who.user_id, host)
                raise KeyConnectError(403, Code.ADMIN_SEATS_FULL, "LiteLLM admin seats are full")
            if gate.refused_write(host, s, method, path):
                log.warning("admin %s refused on %s: %s %s is managed by KeyConnect", who.user_id, host, method, path)
                # admin-plugin "Drift and alerts page" lists these (D11); no query string, it can carry secrets
                after = {"method": method[:8], "path": path.split("?", 1)[0][:1024]}
                audit.record(db, actor=who.user_id, action="gate.refused", source="litellm-admin", after=after)
                await db.commit()
                raise forbidden("Managed by KeyConnect: change this in the KeyConnect workspace")
            await sessions.touch(rt, row)
            db.add(
                GateAccessLog(
                    at=datetime.fromtimestamp(await rt.now(), UTC),
                    user_id=who.user_id,
                    host=host,
                    method=method[:8],
                    path=path[:1024],
                )
            )
            await db.commit()
    except SQLAlchemyError:
        raise unavailable() from None
    return Response(status_code=200, headers={USER_HEADER: who.user_id})
