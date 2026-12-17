"""LAN proxy for the plugin mock (mockups only, not production code).

One origin for LiteLLM and the plugin, reachable from other devices, so LiteLLM's sign-in reaches the plugin frame:
  /kc-plugin/*  -> the plugin mock (plugin_server.py, 127.0.0.1:4610)
  everything    -> the mock LiteLLM (127.0.0.1:4611)
Same origin matches production, where the plugin is served at gateway.<domain>/kc-plugin.

Run: uv run python mockups/admin-surfaces/litellm/lan_proxy.py [--lan]   (port 4620; --lan listens on 0.0.0.0)
"""

import http.client
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 4620
UPSTREAMS = {"/kc-plugin": ("127.0.0.1", 4610), "": ("127.0.0.1", 4611)}
DROP_RESPONSE = {"transfer-encoding", "connection", "content-length"}
DROP_REQUEST = {"connection", "keep-alive", "transfer-encoding"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _proxy(self) -> None:
        host, port = next(v for k, v in UPSTREAMS.items() if self.path.startswith(k))
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        headers = {k: v for k, v in self.headers.items() if k.lower() not in DROP_REQUEST}
        conn = http.client.HTTPConnection(host, port, timeout=60)
        try:
            conn.request(self.command, self.path, body=body or None, headers=headers)
            r = conn.getresponse()
            data = r.read()
        except OSError as e:
            self.send_error(502, f"upstream {host}:{port} unreachable: {e}")
            return
        finally:
            conn.close()
        self.send_response(r.status, r.reason)
        for k, v in r.getheaders():
            if k.lower() not in DROP_RESPONSE:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _proxy

    def log_message(self, fmt: str, *args) -> None:  # quiet: only errors
        if args and str(args[1])[:1] in "45":
            super().log_message(fmt, *args)


if __name__ == "__main__":
    bind = "0.0.0.0" if "--lan" in sys.argv else "127.0.0.1"
    print(f"LiteLLM + plugin on http://localhost:{PORT}/ (listening on {bind})")
    ThreadingHTTPServer((bind, PORT), Handler).serve_forever()
