"""3.2: module manifests validate against module.schema.json (built-in validator, design D2); errors name the
module directory and the field."""

import json
import pathlib

import pytest

from kcdeploy import manifest
from kcdeploy.errors import DeployError

SCHEMA = pathlib.Path(manifest.__file__).resolve().parents[1] / "module.schema.json"

PROVIDES = '[provides]\n"db.keyconnect.url" = "postgresql://keyconnect:${PG_PASSWORD}@postgres:5432/keyconnect"\n'

GOOD = """
[module]
name = "postgres"
description = "Bundled Postgres"
requires = ["net.project"]
publishes = []

[settings.PG_PASSWORD]
required = true
secret = true
doc = "Superuser password"

[settings.PG_IMAGE]
default = "postgres:17-alpine"

[provides]
"db.keyconnect.url" = "postgresql://keyconnect:${PG_PASSWORD}@postgres:5432/keyconnect"

[env]
POSTGRES_PASSWORD = "${PG_PASSWORD}"

[hooks]
up = "hooks/up"
down = "hooks/down"
"""


def test_schema_is_json_and_names_the_draft():
    s = json.loads(SCHEMA.read_text())
    assert s["type"] == "object" and "module" in s["required"] and "provides" in s["required"]


def test_valid_manifest_loads(make_module):
    d = make_module("postgres", GOOD, hooks=("up", "down"))
    m = manifest.load(d)
    assert m.name == "postgres" and m.requires == ("net.project",)
    assert m.settings["PG_PASSWORD"].secret and m.settings["PG_PASSWORD"].required
    assert m.settings["PG_IMAGE"].default == "postgres:17-alpine"
    assert m.provides == {"db.keyconnect.url": "postgresql://keyconnect:${PG_PASSWORD}@postgres:5432/keyconnect"}
    assert m.hooks["up"] == d / "hooks" / "up"


@pytest.mark.parametrize(
    ("toml", "hooks", "expect"),
    [
        (GOOD.replace(PROVIDES, ""), ("up", "down"), "'provides'"),
        (GOOD + '\n[surprise]\nx = "1"\n', ("up", "down"), "'surprise'"),
        (GOOD.replace('name = "postgres"', 'name = "Bad Name"'), ("up", "down"), "module.name"),
        (GOOD.replace("[settings.PG_IMAGE]", "[settings.pg_image]"), ("up", "down"), "settings.pg_image"),
        (GOOD.replace('requires = ["net.project"]', 'requires = ["NET"]'), ("up", "down"), "module.requires[0]"),
        (GOOD.replace('default = "postgres:17-alpine"', "default = 17"), ("up", "down"), "settings.PG_IMAGE.default"),
        (GOOD, ("up",), "hooks.down"),  # missing hook file
        (GOOD.replace('down = "hooks/down"', 'down = "../escape"'), ("up",), "hooks.down"),  # outside the module
        (GOOD.replace('up = "hooks/up"', 'up = "hooks/unknown"\nrestart = "hooks/up"'), ("up", "down"), "'restart'"),
        ("[module\nname=", (), "module.toml"),  # TOML syntax error
    ],
)
def test_invalid_manifest_names_dir_and_field(make_module, toml, hooks, expect):
    d = make_module("broken", toml, hooks=hooks)
    with pytest.raises(DeployError) as e:
        manifest.load(d)
    assert str(d) in str(e.value) and expect in str(e.value)


def test_hook_must_be_executable(make_module):
    d = make_module("noexec", GOOD, hooks=("up", "down"))
    (d / "hooks" / "down").chmod(0o644)
    with pytest.raises(DeployError, match=r"hooks\.down.*executable"):
        manifest.load(d)


def test_missing_manifest(tmp_path):
    with pytest.raises(DeployError, match=r"module\.toml"):
        manifest.load(tmp_path)
