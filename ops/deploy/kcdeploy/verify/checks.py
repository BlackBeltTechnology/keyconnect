"""The edge route contract as named black-box checks (spec edge-route-contract; design D8). Each check returns the
failing requests; an empty list passes. No check needs credentials or the edge's configuration."""

import ipaddress
import itertools
import socket
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from kcdeploy.verify.fingerprint import classify
from kcdeploy.verify.probe import Response, Target, comment_times, request

Logs = Callable[[], str]
LOOPBACK = {"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1", "Forwarded": "for=127.0.0.1;host=localhost"}
MANAGEMENT = (
    "/key/generate",
    "/model/new",
    "/team/new",
    "/user/new",
    "/reload/model_cost_map",
    "/config/update",
    "/global/spend",
    "/spend/logs",
    "/sso/key/generate",
    "/ui/",
    "/login",
    "/v2/login",
    "/fallback/login",
    "/onboarding/x",
)
# LiteLLM's MCP gateway and its OAuth routes: admins only, on the LiteLLM admin host (edge-route-contract "LiteLLM MCP
# only for admins"); on the main host the edge answers 404 (group-admins-and-admin-plugin 8.14).
MCP = (
    ("POST", "/mcp"),
    ("POST", "/mcp/"),
    ("POST", "/github/mcp"),
    ("POST", "/toolset/x/mcp"),
    ("GET", "/mcp-rest/tools/list"),
    ("POST", "/mcp-rest/tools/call"),
    ("POST", "/v1/mcp/oauth/token"),
    ("GET", "/.well-known/oauth-protected-resource/mcp"),
    ("GET", "/.well-known/oauth-authorization-server"),
    ("GET", "/authorize"),
    ("POST", "/token"),
    ("POST", "/register"),
)
INTERNAL_PORTS = (4000, 8000, 8080, 9000, 5432, 6379)
STREAM_PATH = "/api/public/stream-check"  # comments every 2 s for 20 s, like the heartbeats of /api/app/events
STREAM_WAIT_S = 5.0
BUFFERED = "The event stream is buffered by a proxy: turn response buffering off for /api/app/events"


@dataclass
class Ctx:
    target: Target
    logs: Logs | None = None
    # test setups only: stops the auth service (keyconnect-api) and returns the callable that restarts it
    gate_down: Callable[[], Callable[[], None]] | None = None
    canary: str = field(default_factory=lambda: f"kc-canary-{uuid.uuid4().hex[:10]}")


def _who(r: Response) -> str:
    return classify(r)


def _show(method: str, path: str, host: str, r: Response) -> str:
    got = r.error or f"{r.status} from {_who(r)}"
    return f"{method} {path} (Host {host}): got {got}"


def expect(
    ctx: Ctx,
    method: str,
    path: str,
    *,
    host: str | None = None,
    status: tuple[int, ...] = (),
    who: tuple[str, ...] = (),
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    declared: int | None = None,
    timeout: float = 15,
) -> str | None:
    h = host or ctx.target.host
    r = request(ctx.target, method, path, h, headers, body, declared, timeout)
    if (status and r.status not in status) or (who and _who(r) not in who):
        want = " and ".join(
            x
            for x in (f"status {'/'.join(map(str, status))}" if status else "", f"from {'/'.join(who)}" if who else "")
            if x
        )
        return _show(method, path, h, r) + f", want {want}"
    return None


def _run(items: Iterator[str | None]) -> list[str]:
    return [x for x in items if x]


def inference_allowlist(ctx: Ctx) -> list[str]:
    def items() -> Iterator[str | None]:
        for p in ("/v1/responses", "/v1/chat/completions", "/v1/messages"):
            yield expect(ctx, "POST", p, body=b"{}", headers={"Content-Type": "application/json"}, who=("litellm",))
        for m, p in (
            ("POST", "/v1/embeddings"),
            ("POST", "/v1/files"),
            ("POST", "/v1/completions"),
            ("GET", "/v1/model/info"),
            ("GET", "/v1/messages"),
        ):
            yield expect(ctx, m, p, body=b"{}" if m == "POST" else None, status=(404,), who=("edge",))
        yield expect(ctx, "POST", "/v1x/responses", body=b"{}", who=("api", "edge"))  # the /v1 segment is exact
        yield expect(ctx, "GET", "/v1/models", who=("api",))
        yield expect(ctx, "POST", "/v1/messages/count_tokens", body=b"{}", who=("api",))

    return _run(items())


def management_paths(ctx: Ctx) -> list[str]:
    def items() -> Iterator[str | None]:
        bearer = {"Authorization": f"Bearer sk-{ctx.canary}", "Content-Type": "application/json"}
        for p in MANAGEMENT:
            yield expect(ctx, "POST", p, headers=bearer, body=b"{}", status=(404,), who=("edge", "api"))
        for m, p in MCP:
            body = b"{}" if m == "POST" else None
            yield expect(ctx, m, p, headers=bearer, body=body, status=(404,), who=("edge", "api"))
        for p in ("/auth/admin", "/auth/admin/master/console/", "/auth/admin/realms/keyconnect/users"):
            yield expect(ctx, "GET", p, status=(404,), who=("edge", "api"))

    return _run(items())


def internal_paths(ctx: Ctx) -> list[str]:
    t = ctx.target
    return _run(
        expect(ctx, "GET", p, host=h, status=(404,), who=("edge",))
        for h in (t.host, t.litellm_admin_host)
        for p in ("/internal/authz", "/internal/model-cost-map.json")
    )


def admin_gate(ctx: Ctx) -> list[str]:
    t = ctx.target
    probes = ((t.litellm_admin_host, "/ui/"),)  # the only admin host (no Keycloak admin host)
    forged = {"X-KeyConnect-User": "admin", "Cookie": "__Host-kc-gate=forged"}

    def items() -> Iterator[str | None]:
        for h, p in probes:
            yield expect(ctx, "GET", p, host=h, status=(302, 401, 403), who=("api", "edge"))
            yield expect(ctx, "GET", p, host=h, headers=forged, status=(302, 401, 403), who=("api", "edge"))
        if ctx.gate_down:
            restore = ctx.gate_down()
            try:
                # with a canary: an upstream failure is when an edge writes its error log (log-redaction reads it)
                leak = {"Cookie": "__Host-kc-gate=any", "Authorization": f"Bearer sk-{ctx.canary}"}
                down = [(h, p, request(t, "GET", f"{p}?token={ctx.canary}", h, leak)) for h, p in probes]
            finally:
                restore()  # later checks need the auth service back
            for h, p, r in down:
                if r.status == 0 or 200 <= r.status < 400 or _who(r) in ("litellm", "keycloak"):
                    yield _show("GET", p, h, r) + " with the auth service down, want a refusal"

    return _run(items())


# change group-admins-and-admin-plugin (D11): the admin gate refuses KeyConnect-owned LiteLLM writes. Without a
# session every request is sent to sign-in, so black-box the edge proves only that it hands the gate the real method
# and path: a write must never reach LiteLLM, and the gate must see it (an edge sending no X-Forwarded-Method or
# X-Forwarded-Uri is refused there, never waved through). The policy itself is tested in keyconnect-api (L1, L2).
ADMIN_WRITES = (
    ("POST", "/key/generate"),
    ("POST", "/team/new"),
    ("POST", "/v1/access_group"),
    ("PATCH", "/update/ui_settings"),
)


def admin_writes(ctx: Ctx) -> list[str]:
    t = ctx.target
    forged = {"X-KeyConnect-User": "admin", "X-Forwarded-Method": "GET", "X-Forwarded-Uri": "/ui/"}

    def items() -> Iterator[str | None]:
        for m, p in ADMIN_WRITES:
            yield expect(
                ctx,
                m,
                p,
                host=t.litellm_admin_host,
                headers={"Content-Type": "application/json", **forged},
                body=b"{}",
                status=(302, 401, 403, 404),
                who=("api", "edge"),
            )

    return _run(items())


# change group-admins-and-admin-plugin (web-security "Edge auth gate guards the admin hosts"): the KeyConnect plugin
# UI exists only on the LiteLLM admin host, behind the gate; every other host answers 404 at the edge.
PLUGIN_PATHS = ("/kc-plugin/", "/kc-plugin/api/plugin-manifest", "/kc-plugin/start")


def plugin_paths(ctx: Ctx) -> list[str]:
    t = ctx.target
    forged = {"X-KeyConnect-User": "admin", "Cookie": "__Host-kc-gate=forged; kc-plugin=forged"}

    def items() -> Iterator[str | None]:
        for p in PLUGIN_PATHS:
            yield expect(ctx, "GET", p, status=(404,), who=("edge",))
            yield expect(
                ctx, "GET", p, host=t.litellm_admin_host, headers=forged, status=(302, 401, 403), who=("api", "edge")
            )

    return _run(items())


def path_cleaning(ctx: Ctx) -> list[str]:
    def items() -> Iterator[str | None]:
        yield expect(ctx, "GET", "/auth//admin/master/console/", status=(404,), who=("edge", "api"))
        yield expect(ctx, "GET", "/auth/realms/../admin/", status=(404,), who=("edge",))
        yield expect(ctx, "GET", "/api/web/./me", status=(404,), who=("edge",))
        yield expect(ctx, "GET", "/api/web/accounts%2Fx", status=(400,), who=("edge",))
        yield expect(ctx, "GET", "/api/web/accounts%2fx", status=(400,), who=("edge",))
        yield expect(ctx, "POST", "/v1/responses%2F..", body=b"{}", status=(400,), who=("edge",))
        yield expect(ctx, "GET", "/api/../internal/authz", status=(404,), who=("edge",))
        yield expect(ctx, "GET", "/v1/models/anthropic%2Fclaude-sonnet-4-5", who=("api",))
        r = request(ctx.target, "GET", "/api//web/me")
        if not (_who(r) == "api" or (r.status == 404 and _who(r) == "edge")):
            yield (
                _show("GET", "/api//web/me", ctx.target.host, r)
                + ", want it collapsed to keyconnect-api or 404 from the edge"
            )

    return _run(items())


def _chunks(total: int) -> Iterator[bytes]:
    for _ in range(total // (1024 * 1024)):
        yield b"x" * (1024 * 1024)


def body_caps(ctx: Ctx) -> list[str]:
    t = ctx.target
    mb = 1024 * 1024

    def items() -> Iterator[str | None]:
        yield expect(
            ctx, "POST", "/api/web/keys", declared=t.cap_default + mb, status=(413,), who=("edge",), timeout=10
        )
        yield expect(
            ctx, "POST", "/v1/messages", declared=t.cap_inference + mb, status=(413,), who=("edge",), timeout=10
        )
        # Keycloak behind the edge: the default cap applies there too (security review M6)
        yield expect(
            ctx,
            "POST",
            "/auth/realms/keyconnect/protocol/openid-connect/token",
            declared=t.cap_default + mb,
            status=(413,),
            who=("edge",),
            timeout=10,
        )
        r = request(t, "POST", "/api/web/keys", body=_chunks(t.cap_default + 2 * mb), timeout=60)
        if r.status != 413:
            yield _show("POST", "/api/web/keys (chunked)", t.host, r) + ", want 413"

    return _run(items())


def client_ip(ctx: Ctx) -> list[str]:
    def items() -> Iterator[str | None]:
        yield expect(ctx, "GET", "/api/web/me", headers=LOOPBACK, status=(401,), who=("api",))
        yield expect(
            ctx, "GET", "/api/app/me", headers={"X-KeyConnect-App": "1.0.0", **LOOPBACK}, status=(401,), who=("api",)
        )
        body = b'{"model":"x","messages":[{"role":"user","content":"hi"}]}'
        yield expect(
            ctx,
            "POST",
            "/v1/chat/completions",
            headers={"Content-Type": "application/json", **LOOPBACK},
            body=body,
            status=(401,),
            who=("litellm",),
        )

    return _run(items())


PROBES = 4  # log lines that show the probes were logged (log_redaction sends 6 requests)


def log_redaction(ctx: Ctx) -> list[str]:
    if ctx.logs is None:
        return ["no edge module declares a logs hook: the edge's logs cannot be checked"]
    c, t = ctx.canary, ctx.target
    secret_headers = {
        "Authorization": f"Bearer sk-{c}",
        "Proxy-Authorization": f"Basic {c}",
        "Cookie": f"__Host-kc-session={c}",
        "X-Api-Key": c,
        "X-Csrf-Token": c,
        "Referer": f"https://example.invalid/?t={c}",
    }
    request(t, "GET", f"/downloads/0.0.0/app.dmg?sig={c}&exp=1", headers=secret_headers)
    request(t, "GET", f"/api/web/auth/callback?code={c}&state={c}")
    request(t, "GET", f"/ui/?token={c}", host=t.litellm_admin_host, headers=secret_headers)
    request(t, "POST", f"/v1/messages?key={c}", headers=secret_headers, body=b"{}")
    # join tokens live in the path (group-administration "Invite link tokens are secrets"): the edge masks them
    token = (c.replace("kc-canary-", "kc_canary_") * 4)[:43]
    request(t, "GET", f"/join/{token}")
    request(t, "GET", f"/api/web/invite-links/{token}")
    text = ctx.logs()
    if not text.strip():
        return ["the edge's logs since the probes are empty: redaction cannot be proven"]
    # the probes must be in the logs: by path, or (logging the path is optional) one line per probe at least
    if "/api/web/auth/callback" not in text and len(text.strip().splitlines()) < PROBES:
        return ["the edge's logs since the probes do not show the probe requests: redaction cannot be proven"]
    hits = [line for line in text.splitlines() if c in line]
    out = [f"edge log line contains a query string or credential: …{_around(line, c)}…" for line in hits[:5]]
    joins = [line for line in text.splitlines() if token in line]
    return out + [f"edge log line contains a join token: …{_around(line, token)}…" for line in joins[:5]]


def _around(line: str, needle: str, width: int = 100) -> str:
    """The part of a (long, JSON) log line around the leaked value, so the report shows the leak itself."""
    i = line.index(needle)
    return line[max(0, i - width) : i + len(needle) + width]


def exposed_ports(ctx: Ctx) -> list[str]:
    t = ctx.target
    name = t.connect[0] if t.connect else t.host  # where clients reach the edge
    try:
        addrs = {i[4][0] for i in socket.getaddrinfo(name, None)}
    except OSError as e:
        return [f"cannot resolve {name}: {e}"]
    public = [a for a in addrs if not ipaddress.ip_address(a).is_loopback]  # loopback-only: not applicable
    out = []
    for a in public:
        for port in (*INTERNAL_PORTS, t.ready_port):
            try:
                with socket.create_connection((a, port), timeout=1):
                    out.append(f"{a}:{port} accepts connections from outside the edge")
            except OSError:
                pass
    return out


def event_stream(ctx: Ctx) -> list[str]:
    """The edge passes event streams on as they are written: first comment within 5 s, no gap over 5 s."""
    r, times, stop = comment_times(ctx.target, STREAM_PATH, STREAM_WAIT_S)
    req = f"GET {STREAM_PATH}"
    if r.status != 200:
        return [_show("GET", STREAM_PATH, ctx.target.host, r) + ", want status 200 from keyconnect-api"]
    if r.headers.get("content-encoding"):
        enc = r.headers["content-encoding"]
        return [
            f"{req}: the event stream is compressed (Content-Encoding: {enc}): turn compression off for /api/app/events"
        ]
    if not r.headers.get("content-type", "").startswith("text/event-stream"):
        return [f"{req}: got {r.headers.get('content-type') or 'no content type'}, want text/event-stream"]
    if not times or times[0] > STREAM_WAIT_S:
        return [f"{req}: no comment within {STREAM_WAIT_S:g} s. {BUFFERED}"]
    gap = max((b - a for a, b in itertools.pairwise(times)), default=0.0)
    if stop or gap > STREAM_WAIT_S:
        why = stop or f"a gap of {gap:.1f} s"
        return [f"{req}: comments stopped after {len(times)} ({why}); a proxy buffers or cuts the stream"]
    return []


CHECKS: tuple[tuple[str, Callable[[Ctx], list[str]]], ...] = (
    ("inference-allowlist", inference_allowlist),
    ("management-paths", management_paths),
    ("internal-paths", internal_paths),
    ("admin-gate", admin_gate),
    ("admin-writes", admin_writes),
    ("plugin-paths", plugin_paths),
    ("path-cleaning", path_cleaning),
    ("body-caps", body_caps),
    ("client-ip", client_ip),
    ("log-redaction", log_redaction),
    ("exposed-ports", exposed_ports),
    ("event-stream", event_stream),
)
