"""Spike 2.15 helper: a fake keyconnect-api update endpoint for the Tauri updater.

GET /api/app/update/<target>/<arch>/<current_version>?bundle=<bundle_type>
  - records the request (path + X-KeyConnect-App header) in `requests`
  - answers per `mode`: "dynamic" (one release), "static" (platforms map), "older", "none" (204)
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SIG = "dW50cnVzdGVkIGNvbW1lbnQ6IHNwaWtlCg=="  # check() does not verify; download() would


def make_server(mode: str, version: str = "0.1.0"):
    requests: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):  # quiet
            pass

        def do_GET(self):  # noqa: N802
            requests.append({"path": self.path, "app": self.headers.get("X-KeyConnect-App")})
            base = f"http://{self.headers['Host']}/downloads"
            if mode == "none":
                self.send_response(204)
                self.end_headers()
                return
            if mode == "static":
                body = {
                    "version": version,
                    "platforms": {
                        "darwin-aarch64": {"url": f"{base}/mac.app.tar.gz", "signature": SIG},
                        "linux-x86_64-deb": {"url": f"{base}/app.deb", "signature": SIG},
                        "linux-x86_64-appimage": {"url": f"{base}/app.AppImage", "signature": SIG},
                    },
                }
            else:
                v = "0.0.0-alpha.1" if mode == "older" else version  # older than installed 0.0.0
                body = {"version": v, "url": f"{base}/pkg", "signature": SIG}
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, requests
