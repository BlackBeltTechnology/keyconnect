"""keyconnect-api test defaults: the service addresses a deployment sets (settings.ADDRESS_SETTINGS have no default,
modular-server-deployment). Fakes in these tests answer on these names; a test that sets its own value wins."""

import pytest

TEST_ADDRESSES = {
    "KEYCONNECT_REDIS_URL": "redis://redis-kc:6379/0",
    "LITELLM_URL": "http://litellm:4000",
    "LITELLM_REPLICAS_HOST": "litellm",
    "KEYCLOAK_INTERNAL_URL": "http://keycloak:8080/auth",
}


@pytest.fixture(autouse=True)
def service_addresses(monkeypatch):
    import os

    for k, v in TEST_ADDRESSES.items():
        if not os.environ.get(k):
            monkeypatch.setenv(k, v)
