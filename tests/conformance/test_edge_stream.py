"""Event streams through the edge (fix-desktop-reconnecting 2.1, spec edge-route-contract "Event stream check through
the edge"): the slot's edge passes `/api/public/stream-check` on as it is written (first comment within 5 s, then
about every 2 s); the same check through a buffering proxy in front of it fails with the operator hint."""

import http.server
import itertools
import threading
import urllib.request

from kcdeploy.verify import checks
from kcdeploy.verify.probe import Target, comment_times
from kcstack import PROXY


def _target(url: str) -> Target:
    return Target(public_url=url, litellm_admin_host="", kc_admin_host="")


def test_stream_check_passes_through_the_edge(stack):
    r, times, stop = comment_times(_target(PROXY), checks.STREAM_PATH, checks.STREAM_WAIT_S)
    assert r.status == 200 and not stop, (r.status, r.error, stop)
    assert times[0] <= checks.STREAM_WAIT_S, times
    gaps = [b - a for a, b in itertools.pairwise(times)]
    assert len(times) == 10 and all(1.0 <= g <= 3.5 for g in gaps), times  # one about every 2 s


class _Buffering(http.server.BaseHTTPRequestHandler):
    """A proxy with response buffering on: reads the whole upstream answer, then sends it."""

    upstream = PROXY

    def log_message(self, *a):
        pass

    def do_GET(self):
        with urllib.request.urlopen(self.upstream + self.path, timeout=60) as up:
            body, ctype = up.read(), up.headers.get("Content-Type", "")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_stream_check_fails_behind_a_buffering_proxy(stack):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Buffering)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        failures = checks.event_stream(checks.Ctx(_target(f"http://127.0.0.1:{srv.server_address[1]}")))
    finally:
        srv.shutdown()
        srv.server_close()
    assert failures and checks.BUFFERED in failures[0], failures
