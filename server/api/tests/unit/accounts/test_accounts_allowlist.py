"""Per-account model allow-list (gateway-runtime "Per-account model allow-list", "Account metadata written only on
state change"): asked at connect so the account routes at once, hourly with ETag, writes only on change."""

from datetime import timedelta

import pytest
from keyconnect_api.accounts import allowlist, logins
from keyconnect_api.catalog import served
from keyconnect_api.db.models import Account
from keyconnect_plugin.ledger import keys

from .test_accounts_logins import connect


def test_parse_prefixes_ids_and_allows_aliases_of_dated_ids():
    body = {"data": [{"id": "claude-sonnet-4-5-20250929"}, {"id": "claude-3-haiku"}, {"x": 1}]}
    assert allowlist.parse("data", "anthropic", body) == [
        "anthropic/claude-3-haiku",
        "anthropic/claude-sonnet-4-5",
        "anthropic/claude-sonnet-4-5-20250929",
    ]
    assert allowlist.parse("google", "google", {"models": [{"name": "models/gemini-2.5-pro"}]}) == [
        "google/gemini-2.5-pro"
    ]
    assert allowlist.parse("data", "openai", {"error": "x"}) == []


async def _models(deps, aid):
    async with deps.sessions() as s:
        a = await s.get(Account, aid)
        return sorted(a.models), a.models_etag


async def test_new_account_is_routable_at_once(deps, fake_oauth, fake_litellm):
    _, done = await connect(deps, fake_oauth)
    models, etag = await _models(deps, done.account_id)
    assert "anthropic/claude-sonnet-4-5" in models and "anthropic/claude-sonnet-4-5-20250929" in models
    assert etag
    assert "anthropic/claude-sonnet-4-5" in await deps.redis.smembers(
        keys.account_models(account_id=str(done.account_id))
    )
    dep = next(iter(fake_litellm.deployments.values()))
    assert dep["model_info"]["kc_models"] == models


async def test_hourly_check_writes_only_on_change(deps, fake_oauth, fake_litellm, clock):
    _, done = await connect(deps, fake_oauth)
    aid = done.account_id
    assert await allowlist.check_due(deps) == []  # checked at connect
    fake_oauth.models = ["claude-sonnet-4-5-20250929"]  # check N: one model dropped
    clock.t += allowlist.EVERY_S + allowlist.JITTER_S
    updates = fake_litellm.paths().count("/model/update")
    assert await allowlist.check_due(deps) == [aid]
    assert (await _models(deps, aid))[0] == ["anthropic/claude-sonnet-4-5", "anthropic/claude-sonnet-4-5-20250929"]
    assert fake_litellm.paths().count("/model/update") == updates + 1
    assert fake_litellm.calls[-1][1]["model_info"]["kc_models"] == (await _models(deps, aid))[0]
    assert await deps.redis.smembers(keys.account_models(account_id=str(aid))) == {
        "anthropic/claude-sonnet-4-5",
        "anthropic/claude-sonnet-4-5-20250929",
    }
    clock.t += allowlist.EVERY_S + allowlist.JITTER_S  # check N+1: unchanged (304)
    assert await allowlist.check_due(deps) == [aid]
    assert fake_litellm.paths().count("/model/update") == updates + 1
    sent = [c for c in fake_oauth.calls if c["kind"] == "models"]
    assert len(sent) == 3


async def test_failed_check_keeps_the_list(deps, fake_oauth, fake_litellm, clock):
    _, done = await connect(deps, fake_oauth)
    before = await _models(deps, done.account_id)
    fake_oauth.script("models", (500, {}))
    clock.t += allowlist.EVERY_S + allowlist.JITTER_S
    assert await allowlist.check(deps, done.account_id) is False
    assert await _models(deps, done.account_id) == before
    async with deps.sessions() as s:
        a = await s.get(Account, done.account_id)
        assert a.models_checked_at >= deps.now_dt() - timedelta(seconds=1)  # retried in an hour, not each tick


@pytest.fixture
def catalog():
    served.install(
        {
            "glm-4.6": {"litellm_provider": "zai", "mode": "chat"},
            "zai/glm-4.5": {"litellm_provider": "zai", "mode": "chat"},
            "glm-embed": {"litellm_provider": "zai", "mode": "embedding"},
            "gpt-5": {"litellm_provider": "openai", "mode": "chat"},
        }
    )
    yield
    served.install({})


async def test_provider_without_a_list_allows_the_catalog_models_of_its_prefix(deps, catalog):
    a = await logins.connect_api_key(deps, "ben", "g-platform", "zai_glm", {"api_key": "zai-key-1"}, None, None)
    assert (await _models(deps, a.id))[0] == ["zai/glm-4.5", "zai/glm-4.6"]


async def test_failed_list_at_connect_falls_back_to_the_catalog(deps, fake_oauth, catalog):
    served.install({"claude-sonnet-4-5": {"litellm_provider": "anthropic", "mode": "chat"}})
    fake_oauth.script("models", (503, {}))
    _, done = await connect(deps, fake_oauth)
    assert await _models(deps, done.account_id) == (["anthropic/claude-sonnet-4-5"], None)
