"""Log scrubbing (task 10.3, scrubbing half; L1 of 10.42): no tokens, codes, keys or query values in logs."""

import logging

import pytest
from keyconnect_api.security import logscrub
from uvicorn.logging import AccessFormatter

JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ1In0.c2lnbmF0dXJl"


@pytest.mark.parametrize(
    "line",
    [
        f"Authorization: Bearer {JWT}",
        f"id_token_hint={JWT}",
        "refresh failed for refresh_token=abc.def-123",
        "callback ?state=S123&code=C456&session_state=X",
        "key sk-kc-abcdef0123456789 created",
        '{"client_secret": "s3cr3t", "password": "hunter2"}',
        "GET /downloads/1.0/a.msi?exp=1&sig=deadbeef",
        # security review 14.2 L1: provider token formats outside key=value
        "copilot exchange stored gho_ABCDEFabcdef0123456789xyz for account",
        "deployment says ghu_ABCDEFabcdef0123456789xyz",
        "gemini AIzaSyABCDEFabcdef0123456789abcdef01234 rejected",
        "google ya29.a0ABCDEF-abcdef_0123456789 expired",
        '{"detail": "bad api_key tid=abcdef0123456789;exp=1700000000;sku=x:deadbeefcafe"}',
        # admin plugin Health: a connection string in a driver error (admin-plugin "Health diagnostics are safe")
        "could not connect: postgresql://kc:hunter2@db.internal:5432/kc",
    ],
)
def test_secrets_are_redacted(line):
    out = logscrub.scrub(line)
    for secret in (
        JWT, "abc.def-123", "C456", "S123", "abcdef0123456789", "s3cr3t", "hunter2", "deadbeef",
        "ABCDEFabcdef0123456789xyz", "SyABCDEFabcdef0123456789abcdef01234", "a0ABCDEF-abcdef_0123456789",
    ):  # fmt: skip
        assert secret not in out


def test_plain_lines_stay_readable():
    assert logscrub.scrub("status_code=200 user u-ana signed in") == "status_code=200 user u-ana signed in"


def test_access_log_drops_query_strings_and_any_logger_is_scrubbed(caplog):
    logscrub.install()
    logscrub.install()  # idempotent
    with caplog.at_level(logging.INFO):
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d', "1.2.3.4:0", "GET", "/api/web/auth/callback?code=C1&state=S1", "1.1", 302
        )
        logging.getLogger("keyconnect.anything").warning("token endpoint said %s", f"Bearer {JWT}")
    text = caplog.text
    assert "/api/web/auth/callback" in text and "C1" not in text and "S1" not in text and JWT not in text


@pytest.mark.parametrize("path", [f"/join/{'T' * 43}", f"/api/web/invite-links/{'T' * 43}?x=1"])
def test_redacted_access_line_still_formats_with_uvicorns_formatter(path):
    """uvicorn's AccessFormatter unpacks the five args: a redaction must not drop them ("--- Logging error ---")."""
    logscrub.install()
    args = ("1.2.3.4:0", "GET", path, "1.1", 200)
    record = logging.getLogger("uvicorn.access").makeRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', args, None
    )
    line = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False).format(record)
    assert "TTTT" not in line and "[redacted]" in line and line.endswith('HTTP/1.1" 200 OK')
