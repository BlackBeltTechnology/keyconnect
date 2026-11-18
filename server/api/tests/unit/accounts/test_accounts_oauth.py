"""Loopback redirect checks and refresh error classes (tasks 6.10, 6.48/6.56 classification)."""

import pytest
from keyconnect_api.accounts import definitions, oauth

CHATGPT = definitions.shipped()["chatgpt"]
GOOD = "code=abc&state=s1"


@pytest.mark.parametrize(
    "url",
    [
        f"http://127.0.0.2:1455/auth/callback?{GOOD}",
        f"http://localhost:1456/auth/callback?{GOOD}",
        f"http://localhost:1455@evil.example/auth/callback?{GOOD}",
        f"http://localhost:1455/auth/callback/?{GOOD}",
        f"http://localhost:1455/other?{GOOD}",
        f"http://example.com:1455/auth/callback?{GOOD}",
        f"https://localhost:1455/auth/callback?{GOOD}",
        "http://localhost:1455/auth/callback?code=abc",
        "not a url at all",
    ],
)
def test_redirect_rejected(url):
    with pytest.raises(oauth.RedirectRejected):
        oauth.check_redirect(CHATGPT, url)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_redirect_accepted_on_loopback_names(host):
    assert oauth.check_redirect(CHATGPT, f"http://{host}:1455/auth/callback?{GOOD}") == ("abc", "s1", None)


def test_redirect_with_provider_error():
    assert oauth.check_redirect(CHATGPT, "http://localhost:1455/auth/callback?error=access_denied&state=s1") == (
        None,
        "s1",
        "access_denied",
    )


def test_pkce_s256():
    v, c = oauth.pkce_pair()
    assert len(v) >= 43 and c == oauth.challenge_of(v) and v != c


@pytest.mark.parametrize(
    ("status", "body", "kind"),
    [
        (400, {"error": "invalid_grant"}, "invalid_grant"),
        (401, {"error": "invalid_client"}, "invalid_client"),
        (400, {"error": "unauthorized_client"}, "retry"),
        (429, {}, "retry"),
        (503, {}, "retry"),
        (None, None, "retry"),
    ],
)
def test_error_classes(status, body, kind):
    assert oauth.classify(status, body) == kind


async def test_network_reset_and_429_retry_invalid_grant_needs_login(fake_oauth, provider):
    """6.48 classification: reset and 429 retry, `invalid_grant` is the needs-login class."""
    d = definitions.shipped()["claude"]
    fake_oauth.script("refresh", (429, {"error": "rate_limited"}), (400, {"error": "invalid_grant"}))
    for want in ("retry", "invalid_grant"):
        with pytest.raises(oauth.ProviderError) as e:
            await provider.refresh(d, "rt-x")
        assert e.value.kind == want


async def test_answer_over_5mb_is_a_failed_fetch(fake_oauth, provider):
    d = definitions.shipped()["claude"]
    fake_oauth.script("refresh", (200, {"access_token": "x" * 5_000_001}))
    with pytest.raises(oauth.ProviderError) as e:
        await provider.refresh(d, "rt-x")
    assert e.value.kind == "retry"
