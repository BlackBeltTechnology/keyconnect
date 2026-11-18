"""L2 X417 (13.27): keyconnect-api stopped -> an admin's `gateway.<domain>/key/list` is refused (fail closed) and
LiteLLM's access log has no entry for it. Restores keyconnect-api."""

import time

from kcstack import wait_until
from test_websec_gate import PORT, admin_api  # noqa: F401 (fixture)
from test_websec_outage import GW, compose, gate_session, healthy, logs


def test_admin_request_refused_while_api_stopped(admin_api):  # noqa: F811
    b = gate_session(GW, admin_api)
    assert b.go("GET", f"http://{GW}:{PORT}/key/list").status_code != 302  # the gate admits it while api is up
    time.sleep(1.1)
    since = time.time()
    compose("stop", "keyconnect-api")
    try:
        r = b.go("GET", f"http://{GW}:{PORT}/key/list?probe=x417")
    finally:
        compose("start", "keyconnect-api")
        assert wait_until(lambda: healthy("keyconnect-api"), 90)
    assert r.status_code >= 500 or r.status_code == 403, r.status_code
    assert "probe=x417" not in logs(since, "litellm", "litellm-b")  # keyconnect-api itself also calls /key/list
