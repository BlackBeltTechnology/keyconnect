"""WP-accounts L1 fixtures: fake provider OAuth (in-process ASGI), provider client on it, key ring."""

import httpx
import pytest
from fake_oauth import FakeOAuth
from keyconnect_api.accounts import crypto
from keyconnect_api.accounts.oauth import ProviderClient


@pytest.fixture
def fake_oauth() -> FakeOAuth:
    return FakeOAuth()


@pytest.fixture
async def provider(fake_oauth):
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=fake_oauth.app))
    yield ProviderClient(http)
    await http.aclose()


@pytest.fixture
def ring() -> crypto.KeyRing:
    spec = crypto.new_key_spec("k1")
    return crypto.KeyRing("k1", {"k1": crypto._parse(spec)[1]})
