"""5.2: upstream fingerprints on recorded responses."""

import pytest

from kcdeploy.verify.fingerprint import classify
from kcdeploy.verify.probe import Response

LITELLM_401 = (
    b'{"error":{"message":"Authentication Error, No api key passed in.",'
    b'"type":"auth_error","param":"None","code":"401"}}'
)


@pytest.mark.parametrize(
    ("resp", "who"),
    [
        (
            Response(
                401,
                {"x-keyconnect-api": "1.4", "content-type": "application/json"},
                b'{"error":{"type":"keyconnect_unauthenticated"}}',
            ),
            "api",
        ),
        (Response(302, {"x-keyconnect-api": "1.4", "location": "/api/web/auth/gate/login?rd=/ui/"}), "api"),
        (Response(401, {"content-type": "application/json"}, LITELLM_401), "litellm"),
        (Response(200, {"x-litellm-version": "1.80.0"}, b"{}"), "litellm"),
        (Response(200, {"content-type": "text/html"}, b"<html><title>LiteLLM Dashboard</title></html>"), "litellm"),
        (
            Response(
                200, {"content-type": "text/html"}, b"<html><title>Keycloak Administration Console</title></html>"
            ),
            "keycloak",
        ),
        (Response(200, {}, b'{"realm":"keyconnect","public_key":"..."}'), "keycloak"),
        (Response(404, {"server": "Caddy"}, b""), "edge"),
        (Response(404, {"content-type": "text/plain"}, b"404 page not found\n"), "edge"),
        (Response(400, {"server": "nginx"}, b"<html><center>nginx</center></html>"), "edge"),
        (Response(0, error="connect failed"), "none"),
    ],
)
def test_classify(resp, who):
    assert classify(resp) == who
