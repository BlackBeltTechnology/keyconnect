"""Settings file of a new server on a real database (release-deployment "Settings file seeds a new server", "Seed runs
once and never overwrites", "Settings file holds no secrets") and the redis-kc copy of short names and timeouts."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from keyconnect_api import seed
from keyconnect_api.accounts import logins, route_settings, shared
from keyconnect_api.db.models import AuditEvent, Group, GroupSharingRules, Setting
from keyconnect_api.errors import Code, KeyConnectError
from keyconnect_api.gateway import durable
from keyconnect_api.groupadmin import links
from keyconnect_api.identity import rules
from keyconnect_plugin.ledger import keys
from sqlalchemy import select

FILE = """version: 1
inviteLinkMaxDays: 14
groups:
  - name: platform
    rules: {highestLimit: 70, defaultLimit: 40}
  - name: design
models:
  shortNames: {sonnet: anthropic/claude-sonnet-4-5}
  timeouts: {anthropic/claude-sonnet-4-5: {timeout: 300, streamTimeout: 60}}
"""
PROVIDER = """sharedProviders:
  - provider: deepseek
    name: Company DeepSeek
    keyFile: deepseek.key
    weeklyBudgetUsd: 100
    groupCaps: {platform: 60}
"""


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "seed.yaml").write_text(FILE)
    (tmp_path / "deepseek.key").write_text("sk-deepseek-secret-0001\n")
    return tmp_path


async def _apply(sessions, folder):
    return await seed.apply(sessions, folder / "seed.yaml", folder / "default.yaml")


async def _all(sessions, model):
    async with sessions() as s:
        return list((await s.execute(select(model))).scalars())


async def test_new_server_gets_its_settings(sessions, folder):
    ids = await _apply(sessions, folder)
    groups = {g.name: g.id for g in await _all(sessions, Group)}
    assert set(groups) == {"platform", "design"} and sorted(ids) == sorted(groups.values())
    stored = {r.group_id: rules.effective(r) for r in await _all(sessions, GroupSharingRules)}
    assert (stored[groups["platform"]]["highestLimit"], stored[groups["platform"]]["defaultLimit"]) == (70, 40)
    assert stored[groups["design"]] == rules.DEFAULTS
    async with sessions() as s:
        assert await links.get_max_days(s) == 14
        assert await route_settings.load(s, route_settings.SHORT_NAMES) == {"sonnet": "anthropic/claude-sonnet-4-5"}
        timeouts = await route_settings.load(s, route_settings.MODEL_KEY)
        assert timeouts == {"anthropic/claude-sonnet-4-5": {"timeout": 300, "stream_timeout": 60}}
    (row,) = [e for e in await _all(sessions, AuditEvent) if e.action == "settings.seed"]
    assert row.after["groups"] == ["design", "platform"]


async def test_second_start_changes_nothing(sessions, folder, caplog):
    await _apply(sessions, folder)
    async with sessions() as s, s.begin():
        for r in (await s.execute(select(GroupSharingRules))).scalars():
            r.rules = {**r.rules, "highestLimit": 80}  # an admin's change
    caplog.set_level("INFO")
    assert await _apply(sessions, folder) is None
    assert {r.rules["highestLimit"] for r in await _all(sessions, GroupSharingRules)} == {80}
    assert "is ignored" in caplog.text


async def test_file_without_groups_is_read_again_until_the_first_group(sessions, folder):
    (folder / "seed.yaml").write_text("version: 1\ninviteLinkMaxDays: 14\ngroups: []\n")
    assert await _apply(sessions, folder) == []
    async with sessions() as s, s.begin():
        (await s.get(Setting, links.SETTING)).value = {"days": 30}  # an admin's change
    assert await _apply(sessions, folder) is None  # the same file: the admin's value stays
    async with sessions() as s:
        assert await links.get_max_days(s) == 30
    (folder / "seed.yaml").write_text(FILE)
    assert len(await _apply(sessions, folder)) == 2
    async with sessions() as s:
        assert await links.get_max_days(s) == 14
    (folder / "seed.yaml").write_text(FILE.replace("name: design", "name: data"))
    assert await _apply(sessions, folder) is None  # groups exist: the admin site owns the settings
    assert {g.name for g in await _all(sessions, Group)} == {"platform", "design"}


async def test_running_server_is_left_alone(sessions, folder, people):
    await people.group("g-old", "platform")
    (folder / "seed.yaml").write_text("not even: valid")
    assert await _apply(sessions, folder) is None
    assert [g.name for g in await _all(sessions, Group)] == ["platform"]


async def test_two_replicas_seed_once(sessions, folder):
    done = await asyncio.gather(*[_apply(sessions, folder) for _ in range(4)])
    assert sum(d is not None for d in done) == 1
    assert len(await _all(sessions, Group)) == 2


async def test_wrong_file_stops_the_start_and_writes_nothing(sessions, folder):
    (folder / "seed.yaml").write_text(FILE.replace("defaultLimit: 40", "defaultLimit: 90"))
    with pytest.raises(seed.SeedError, match=r"groups\[0\]\.rules\.defaultLimit"):
        await _apply(sessions, folder)
    assert await _all(sessions, Group) == []


async def test_no_file_uses_the_default_and_leaves_the_first_group_to_the_admin(sessions, tmp_path):
    (tmp_path / "default.yaml").write_text("version: 1\n")
    assert await _apply(sessions, tmp_path) is None
    assert await _all(sessions, Group) == []


async def test_shared_provider_waits_for_litellm_then_connects_once(sessions, redis, folder, monkeypatch, caplog):
    (folder / "seed.yaml").write_text(FILE + PROVIDER)
    await _apply(sessions, folder)
    assert "sk-deepseek" not in json.dumps([x.value for x in await _all(sessions, Setting)])
    calls, caps = [], []
    down = KeyConnectError(503, Code.UNAVAILABLE, "The gateway did not accept the account. Try again.")

    async def connect(deps, who, provider, values, budget, **kw):
        calls.append((provider, values, budget, kw["label"], kw["managed"]))
        if len(calls) == 1:
            raise down
        return SimpleNamespace(id="a-1")

    async def set_caps(_sessions, _r, _who, account_id, changes):
        caps.append((account_id, list(changes.values())))

    monkeypatch.setattr(shared, "connect", connect)
    monkeypatch.setattr(shared, "set_caps", set_caps)
    deps = SimpleNamespace(sessions=sessions, redis=redis)
    with pytest.raises(KeyConnectError):
        await seed.connect_waiting(deps, folder)
    assert await seed.connect_waiting(deps, folder) == 0
    assert calls[1] == ("deepseek", {"api_key": "sk-deepseek-secret-0001"}, 100, "Company DeepSeek", False)
    assert caps == [("a-1", [60])]
    assert await seed.connect_waiting(deps, folder) == 0 and len(calls) == 2
    assert "sk-deepseek" not in caplog.text


async def test_refused_key_is_logged_and_not_tried_again(sessions, redis, folder, monkeypatch, caplog):
    (folder / "seed.yaml").write_text(FILE + PROVIDER)
    await _apply(sessions, folder)

    async def connect(*_a, **_kw):
        raise KeyConnectError(400, Code.BAD_REQUEST, "This doesn't look like a key for this provider.")

    monkeypatch.setattr(shared, "connect", connect)
    assert await seed.connect_waiting(SimpleNamespace(sessions=sessions, redis=redis), folder) == 0
    assert "Company DeepSeek from the settings file was not connected" in caplog.text
    assert [e.action for e in await _all(sessions, AuditEvent)].count("settings.seed_provider") == 1


async def test_a_server_nobody_answers_for_waits_behind_the_others(sessions, redis, folder, monkeypatch):
    """The person's own server may start after KeyConnect: tried again, and the next provider is not held up."""
    second = PROVIDER.replace("sharedProviders:\n", "").replace("Company DeepSeek", "Second")
    (folder / "seed.yaml").write_text(FILE + PROVIDER + second)
    await _apply(sessions, folder)
    calls = []

    async def connect(*_a, label, **_kw):
        calls.append(label)
        if calls == ["Company DeepSeek"]:
            raise KeyConnectError(400, Code.BAD_REQUEST, logins.NO_ANSWER)
        return SimpleNamespace(id="a-1")

    async def set_caps(*_a) -> None: ...

    monkeypatch.setattr(shared, "connect", connect)
    monkeypatch.setattr(shared, "set_caps", set_caps)
    deps = SimpleNamespace(sessions=sessions, redis=redis)
    with pytest.raises(KeyConnectError):
        await seed.connect_waiting(deps, folder)
    assert [await seed.connect_waiting(deps, folder) for _ in range(2)] == [1, 0]
    assert calls == ["Company DeepSeek", "Second", "Company DeepSeek"]


async def test_empty_redis_gets_short_names_and_timeouts_back(sessions, redis, folder):
    await _apply(sessions, folder)
    await redis.flushdb()
    await durable.rehydrate_model_settings(redis, sessions)
    assert json.loads(await redis.get(keys.cfg_short_names())) == {"sonnet": "anthropic/claude-sonnet-4-5"}
    assert json.loads(await redis.get(keys.cfg_model_settings())) == {
        "anthropic/claude-sonnet-4-5": {"timeout": 300, "stream_timeout": 60}
    }
