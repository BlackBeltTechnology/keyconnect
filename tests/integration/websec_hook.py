"""Webhook capture for WP-websec's operator-alert L2 tests (`websec_compose.yaml`).

POST /hook stores the JSON body (with arrival time) and answers the configured status; GET /_posts lists them;
POST /_status?code=500 sets the answer; POST /_reset clears posts and status.
"""

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

STATE: dict = {"posts": [], "status": 200}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: object = None) -> None:
        raw = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path == "/_posts":
            self._send(200, STATE["posts"])
        else:
            self._send(200 if self.path == "/healthz" else 404, {})

    def do_POST(self) -> None:
        u = urlsplit(self.path)
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if u.path == "/hook":
            STATE["posts"].append({"at": time.time(), "query": u.query, "body": json.loads(raw or b"null")})
            self._send(STATE["status"], {})
        elif u.path == "/_status":
            STATE["status"] = int(parse_qs(u.query)["code"][0])
            self._send(200, {})
        elif u.path == "/_reset":
            STATE.update(posts=[], status=200)
            self._send(200, {})
        else:
            self._send(404, {})

    def log_message(self, *args: object) -> None:
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1])), Handler).serve_forever()
