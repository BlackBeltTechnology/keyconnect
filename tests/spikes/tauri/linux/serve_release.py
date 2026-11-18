"""Spike 2.15 (throwaway): serve real signed .deb/.rpm releases to the spike app inside the container.
GET /api/app/update/... -> manifest for the artifacts in DIR (version VERSION); anything else -> file.
Logs each request path to stdout. Usage: python3 serve_release.py DIR VERSION PORT"""

import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DIR, VERSION, PORT = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])


def entry(ext):
    pkg = next(DIR.glob(f"*.{ext}"))
    return {"url": f"http://127.0.0.1:{PORT}/{pkg.name}", "signature": (DIR / f"{pkg.name}.sig").read_text()}


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(DIR), **k)

    def log_message(self, fmt, *args):
        print("SERVER", self.path, flush=True)

    def do_GET(self):  # noqa: N802
        if not self.path.startswith("/api/app/update/"):
            return super().do_GET()
        arch = self.path.split("/")[5]
        body = json.dumps({"version": VERSION, "platforms": {
            f"linux-{arch}-deb": entry("deb"), f"linux-{arch}-rpm": entry("rpm")}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
