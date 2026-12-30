"""`compat.claudeCode` of the git-managed config file mirrored to redis-kc `kc:cfg:compat` (validated with the
plugin's parser); an invalid section is refused and the last mirrored settings stay."""

import json

import fakeredis
import pytest
from keyconnect_api.gateway import compat
from keyconnect_plugin.compat import claude_code
from keyconnect_plugin.ledger import keys


@pytest.fixture
def r():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


async def test_no_config_file_keeps_what_another_server_mirrored(r, tmp_path):
    """A keyconnect-api without the config folder never writes; the file without the section mirrors the defaults."""
    f = tmp_path / "config.yaml"
    f.write_text("compat:\n  claudeCode:\n    enabled: false\n")
    assert await compat.mirror(r, f)
    assert await compat.mirror(r, tmp_path / "missing.yaml")
    assert claude_code.parse(await r.get(keys.cfg_compat())).enabled is False
    f.write_text("catalog: {}\n")
    assert await compat.mirror(r, f)
    assert claude_code.parse(await r.get(keys.cfg_compat())) == claude_code.Settings()


async def test_file_without_the_section_mirrors_the_defaults(r, tmp_path):
    (tmp_path / "c.yaml").write_text("catalog:\n  acceptNext: false\n")
    assert await compat.mirror(r, tmp_path / "c.yaml")
    assert json.loads(await r.get(keys.cfg_compat()))["enabled"] is True


async def test_section_mirrored_and_changes_follow(r, tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text("compat:\n  claudeCode:\n    enabled: false\n    version: 2.2.0\n    headers: {X-Extra: '1'}\n")
    assert await compat.mirror(r, f)
    s = claude_code.parse(await r.get(keys.cfg_compat()))
    assert (s.enabled, s.version, dict(s.headers)) == (False, "2.2.0", {"x-extra": "1"})
    f.write_text("compat:\n  claudeCode:\n    enabled: true\n")
    assert await compat.mirror(r, f)
    assert claude_code.parse(await r.get(keys.cfg_compat())).enabled is True


@pytest.mark.parametrize(
    "section",
    [
        "    headers: {Authorization: 'Bearer x'}\n",
        "    headers: {x-api-key: k}\n",
        '    identity: "a\\nb"\n',
        "    enabled: maybe\n",
    ],
)
async def test_invalid_section_refused_last_settings_stay(r, tmp_path, caplog, section):
    f = tmp_path / "config.yaml"
    f.write_text("compat:\n  claudeCode:\n    version: 2.2.0\n")
    assert await compat.mirror(r, f)
    f.write_text("compat:\n  claudeCode:\n" + section)
    assert not await compat.mirror(r, f)
    assert claude_code.parse(await r.get(keys.cfg_compat())).version == "2.2.0"
    assert "compat.claudeCode" in caplog.text and "refused" in caplog.text
