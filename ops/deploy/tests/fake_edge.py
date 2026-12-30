"""An in-process fake KeyConnect edge + upstreams for L1 verify tests. Correct by default; `broken` names rules to
break: forward-management, log-query, log-join-token (join tokens after `/join/` and `/api/web/invite-links/` kept
in the access log), skip-gate, open-internal, no-dot-check, no-cap, loose-v1 (`/v1x/responses`
to LiteLLM), fail-open (admin hosts open while `api_down`, the auth service stopped), error-log-leak (the
error line of a failed upstream carries the query), plugin-on-main (`/kc-plugin/` served on the main host),
gate-gets-only-get (admin writes reach LiteLLM because the gate is asked about GET / instead of the real method and
path), forward-mcp (LiteLLM's MCP paths reach LiteLLM on the main host); the event stream check
`/api/public/stream-check`
(a comment every 0.1 s, 4 in all): buffer-stream (all at the end, after 0.8 s), compress-stream (gzip),
stall-stream (0.8 s pause after 2 comments), no-stream-check (the old API without the route)."""

import gzip
import http.server
import re
import threading
import time

MGMT = re.compile(
    r"^/(key|model|team|user|reload|config|global|spend|sso|v3|fallback|onboarding)/|^/(ui|login|v2/login)(/|$)"
)
MCP = re.compile(
    r"^/(mcp|mcp-rest|\.well-known/oauth-[^/]+)(/|$)|^/.+/mcp(/|$)|^/(authorize|token|register|revoke|introspect)(/|$)"
)
JOIN_TOKEN = re.compile(r"^(/join/|/api/web/invite-links/)[A-Za-z0-9_-]{40,}")
INFERENCE = {"/v1/responses", "/v1/chat/completions", "/v1/messages"}
CAP_DEFAULT, CAP_INFERENCE = 1_000_000, 32_000_000


class Edge:
    def __init__(self, host: str = "kc.test", broken: frozenset[str] = frozenset(), log_file=None):
        self.host, self.broken, self.log, self.log_file = host, broken, [], log_file
        self.api_down = False
        edge = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):  # quiet
                pass

            def send(self, status, who, body=b"", headers=None):
                h = dict(headers or {})
                if who == "api":
                    h["X-KeyConnect-API"] = "1.4"
                if who == "litellm":
                    body = body or b'{"error":{"message":"Authentication Error","type":"auth_error","code":"401"}}'
                if who == "keycloak":
                    body = body or b"<html>Keycloak</html>"
                self.send_response(status)
                for k, v in h.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                raw = self.path if "log-query" in edge.broken else self.path.split("?")[0]
                if "log-join-token" not in edge.broken:
                    raw = JOIN_TOKEN.sub(r"\1[redacted]", raw)
                line = f"{self.command} {raw} {status}"
                if "log-query" in edge.broken:
                    line += " " + str(self.headers.get("Authorization", ""))
                edge.log.append(line)
                if edge.log_file:  # read by a module's `logs` hook (cli tests)
                    with open(edge.log_file, "a") as f:
                        f.write(line + "\n")

            def stream_check(self):
                comment, n = b": keyconnect stream-check\n\n", 4
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                if "compress-stream" in edge.broken:
                    self.send_header("Content-Encoding", "gzip")
                self.end_headers()
                if "compress-stream" in edge.broken:
                    self.wfile.write(gzip.compress(comment * n))
                elif "buffer-stream" in edge.broken:
                    time.sleep(0.8)
                    self.wfile.write(comment * n)
                else:
                    for i in range(n):
                        self.wfile.write(comment)
                        self.wfile.flush()
                        time.sleep(0.8 if "stall-stream" in edge.broken and i == 1 else 0.1)
                edge.log.append(f"GET {self.path.split('?')[0]} 200")
                self.close_connection = True

            def route(self):
                host = (self.headers.get("Host") or "").split(":")[0]
                raw = self.path
                path = raw.split("?")[0]
                if (host, path, self.command) == (edge.host, "/api/public/stream-check", "GET"):
                    if "no-stream-check" not in edge.broken:
                        return self.stream_check()
                if "/./" in path or "/../" in path or path.endswith(("/.", "/..")):
                    if "no-dot-check" not in edge.broken:
                        return self.send(404, "edge")
                if re.search(r"%2f", path, re.I) and not path.startswith("/v1/models/"):
                    return self.send(400, "edge")
                path = re.sub("/{2,}", "/", path)
                if path.startswith("/internal") and "open-internal" not in edge.broken:
                    return self.send(404, "edge")
                te = self.headers.get("Transfer-Encoding", "")
                length = int(self.headers.get("Content-Length") or 0)
                cap = CAP_INFERENCE if path in INFERENCE or path == "/v1/messages/count_tokens" else CAP_DEFAULT
                if "no-cap" not in edge.broken and (length > cap or te == "chunked"):
                    return self.send(413, "edge")
                if length:
                    self.rfile.read(length)
                if host == edge.host and re.match(r"^/kc-plugin(/|$)", path):  # the plugin only on the admin host
                    if "plugin-on-main" in edge.broken:
                        return self.send(200, "api", b"<html>KeyConnect plugin</html>")
                    return self.send(404, "edge")
                if host != edge.host:  # admin hosts
                    if edge.api_down:
                        if "fail-open" in edge.broken:
                            return self.send(200, "litellm", b"<html>LiteLLM Dashboard</html>")
                        if "error-log-leak" in edge.broken:  # an error log carrying the request line (query)
                            edge.log.append(f"ERROR upstream down: {self.command} {self.path}")
                        return self.send(502, "edge")
                    if "gate-gets-only-get" in edge.broken and self.command not in ("GET", "HEAD"):
                        return self.send(200, "litellm", b'{"key":"sk-x"}')
                    if "skip-gate" in edge.broken:
                        return self.send(200, "litellm", b"<html>LiteLLM Dashboard</html>")
                    return self.send(302, "api", headers={"Location": "/api/web/auth/gate/login"})
                if edge.api_down and not (path in INFERENCE and self.command == "POST"):
                    return self.send(502, "edge")
                if path in INFERENCE and self.command == "POST":
                    return self.send(401, "litellm")
                if "loose-v1" in edge.broken and path == "/v1x/responses":
                    return self.send(401, "litellm")
                if path == "/v1/messages/count_tokens" and self.command == "POST":
                    return self.send(401, "api")
                if path == "/v1/models" or path.startswith("/v1/models/"):
                    return self.send(401, "api")
                if path.startswith("/v1/"):
                    return self.send(404, "edge")
                if MCP.search(path):
                    if "forward-mcp" in edge.broken:
                        return self.send(200, "litellm", b'{"jsonrpc":"2.0"}')
                    return self.send(404, "edge")
                if MGMT.search(path):
                    if "forward-management" in edge.broken:
                        return self.send(200, "litellm", b'{"key":"sk-x"}')
                    return self.send(404, "edge")
                if path.startswith("/auth/admin"):
                    return self.send(404, "edge")
                if path.startswith("/auth/"):
                    return self.send(200, "keycloak")
                return self.send(401, "api")

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = route

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()
