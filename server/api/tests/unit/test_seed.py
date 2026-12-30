"""Settings file of a new server (release-deployment "Settings file seeds a new server"): reading and checking."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from keyconnect_api import seed
from keyconnect_api.accounts import definitions

ROOT = Path(__file__).resolve().parents[4]
DEFAULT = ROOT / "ops/api/seed.yaml"


def _file(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "seed.yaml"
    p.write_text("version: 1\n" + body)
    return p


def _problems(tmp_path: Path, body: str) -> list[str]:
    path = _file(tmp_path, body)
    try:
        s = seed.read(path)
    except seed.SeedError as e:
        return e.problems
    return seed.problems(s, tmp_path, definitions.shipped())


def _provider(tmp_path: Path, extra: str = "", key_file: str = "deepseek.key") -> str:
    (tmp_path / "deepseek.key").write_text("sk-secret-value-123456\n")
    return f"sharedProviders:\n  - provider: deepseek\n    keyFile: {key_file}\n    weeklyBudgetUsd: 100\n{extra}"


def test_default_file_is_valid_and_changes_nothing() -> None:
    s = seed.read(DEFAULT)
    assert seed.problems(s, DEFAULT.parent, {}) == []
    assert (s.groups, s.sharedProviders, s.inviteLinkMaxDays) == ([], [], 7)


@pytest.mark.parametrize(
    ("body", "problem"),
    [
        ("groups:\n  - name: a\n\trules: {}\n", "line 4: not valid YAML (found character '\\t' that cannot start any"),
        ("groups:\n  - name: platform\n    rules: {highestLimit: 70\nmodels: {}\n", "line 5: not valid YAML ("),
        ('groups:\n  - name: "sk-secret\nmodels: {}\n', "; check from line 3 on"),
    ],
)
def test_yaml_mistake_names_the_line_and_the_reason(tmp_path: Path, body: str, problem: str) -> None:
    [found] = _problems(tmp_path, body)
    assert problem in found and "sk-secret" not in found


def test_every_field_of_the_default_file_works_when_uncommented(tmp_path: Path) -> None:
    lines = DEFAULT.read_text().splitlines()
    start = lines.index("groups: []")
    end = lines.index("models:")
    groups = [x.removeprefix("# ") for x in lines[start + 1 : end] if x.startswith("# ")]
    assert _problems(tmp_path, "\n".join(groups)) == []
    provider = [x.removeprefix("#") for x in lines[lines.index("sharedProviders: []") + 1 :]]
    (tmp_path / "deepseek.key").write_text("sk-x")
    body = "groups: [{name: platform}]\nsharedProviders:\n" + "\n".join(provider)
    assert _problems(tmp_path, body) == []


def test_examples_ship_the_default_file() -> None:
    examples = [p for p in (ROOT / "docs/deploy/examples").glob("*/setup.toml")]
    copies = {p.parent.name for p in examples if (p.parent / "config/seed.yaml").is_file()}
    assert copies == {p.parent.name for p in examples} - {"test", "staging"}
    for name in copies:
        folder = ROOT / "docs/deploy/examples" / name
        assert (folder / "config/seed.yaml").read_text() == DEFAULT.read_text(), name
        assert 'KEYCONNECT_CONFIG_DIR = "config"' in (folder / "setup.toml").read_text(), name


def test_limit_out_of_range_names_the_field(tmp_path: Path) -> None:
    body = "groups: [{name: platform, rules: {highestLimit: 70, defaultLimit: 90}}]"
    assert _problems(tmp_path, body) == ["groups[0].rules.defaultLimit must be 10..highestLimit in steps of 5"]


@pytest.mark.parametrize(
    ("body", "said"),
    [
        ("gropus: []", "gropus: unknown field"),
        ("groups: [{name: a, rules: {maxLimit: 5}}]", "groups[0].rules.maxLimit: unknown field"),
        ("groups: [{name: a}, {name: A}]", "groups[1].name: A is there twice"),
        ("inviteLinkMaxDays: 5", "inviteLinkMaxDays: 1, 7, 14 or 30"),
        ("models: {shortNames: {a/b: x/y}}", "models.shortNames.a/b: a short name is one word without a slash"),
        ("models: {timeouts: {x/y: {timeout: 5}}}", "models.timeouts.x/y.timeout: At least 30 s."),
        ("groups: [", "line 2: not valid YAML (expected the node content, but found '<stream end>')"),
    ],
)
def test_mistakes_are_named(tmp_path: Path, body: str, said: str) -> None:
    assert said in _problems(tmp_path, body)


def test_a_pasted_key_is_refused_and_not_shown(tmp_path: Path) -> None:
    path = _file(tmp_path, _provider(tmp_path, "    key: sk-pasted-000\n"))
    with pytest.raises(seed.SeedError) as e:
        seed.read(path)
    assert "sharedProviders[0].key: put the key in a file and name it in keyFile" in str(e.value)
    assert "sk-pasted" not in str(e.value)


def test_a_key_in_the_other_fields_is_refused(tmp_path: Path) -> None:
    found = _problems(tmp_path, _provider(tmp_path, "    fields: {api_key: sk-pasted-000}\n"))
    assert found == ["sharedProviders[0].fields.api_key: put the key in a file and name it in keyFile"]


def _own_server(tmp_path: Path, fields: str) -> list[str]:
    path = _file(tmp_path, _provider(tmp_path, f"    fields: {fields}\n"))
    d = definitions.shipped()["deepseek"]
    base = definitions.ConnectField(name="api_base", label="API Base", kind="url", required=True)
    d = d.model_copy(update={"fields": [definitions.API_KEY_FIELD, base, *definitions.PRICE_FIELDS]})
    return seed.problems(seed.read(path), tmp_path, {"deepseek": d})


def test_own_server_takes_its_price_as_a_number_or_text(tmp_path: Path) -> None:
    fields = "{api_base: https://llm.example.com/v1, input_price_per_1m: 0.5, output_price_per_1m: '0'}"
    assert _own_server(tmp_path, fields) == []


def test_own_server_without_a_price_is_named(tmp_path: Path) -> None:
    assert _own_server(tmp_path, "{api_base: https://llm.example.com/v1, input_price_per_1m: -1}") == [
        "sharedProviders[0].fields.input_price_per_1m: use a number such as 0.50, or 0 if it costs nothing",
        "sharedProviders[0].fields.output_price_per_1m: Output price, $ per 1M tokens is missing",
    ]


@pytest.mark.parametrize("name", ["../deepseek.key", "/etc/passwd", "link.key"])
def test_key_file_outside_the_folder_is_refused(tmp_path: Path, name: str) -> None:
    folder = tmp_path / "config"
    folder.mkdir()
    (tmp_path / "deepseek.key").write_text("sk-x")
    (folder / "link.key").symlink_to(tmp_path / "deepseek.key")
    found = _problems(folder, _provider(folder, key_file=name))
    assert found == ["sharedProviders[0].keyFile: the file must be in the folder of seed.yaml"]


def test_missing_key_file_and_unknown_group(tmp_path: Path) -> None:
    found = _problems(tmp_path, _provider(tmp_path, "    groupCaps: {data: 20}\n", key_file="none.key"))
    assert found == [
        "sharedProviders[0].keyFile: none.key is missing or empty",
        "sharedProviders[0].groupCaps.data: no such group in this file",
    ]


def test_export_keeps_only_what_differs_and_no_people() -> None:
    rules = {**seed.sharing_rules.DEFAULTS, "highestLimit": 70}
    rules["spareOrder"] = [{"key": "owner", "rank": ["u-1"]}, {"key": "headroom", "dir": "desc"}]
    assert seed._own_rules(rules) == {"highestLimit": 70, "spareOrder": [{"key": "headroom", "dir": "desc"}]}


@pytest.mark.parametrize("has_file", [True, False])
async def test_only_a_server_with_the_settings_file_connects_its_providers(tmp_path, monkeypatch, has_file) -> None:
    """A second server without the folder once found "the key file is missing" and gave the provider up for both."""
    if has_file:
        (tmp_path / "seed.yaml").write_text("version: 1\n")
    looped = []

    async def nothing(*a: object) -> list:
        return []

    async def waiting(*a: object) -> list:
        return [{"provider": "deepseek"}]

    async def loop(folder: Path) -> None:
        looped.append(folder)

    class Session:
        async def __aenter__(self) -> "Session":
            return self

        async def __aexit__(self, *a: object) -> None: ...

    cfg = SimpleNamespace(config_file=str(tmp_path / "config.yaml"), default_seed_file="/none")
    monkeypatch.setattr(seed.settings, "load", lambda: cfg)
    monkeypatch.setattr(seed.identity_service, "get", lambda: SimpleNamespace(sessions=Session))
    monkeypatch.setattr(seed, "apply", nothing)
    monkeypatch.setattr(seed, "_waiting", waiting)
    monkeypatch.setattr(seed, "_connect_loop", loop)
    await seed.start()
    await asyncio.sleep(0)
    await seed.stop()
    assert looped == ([tmp_path] if has_file else [])


async def test_refused_start_ends_with_the_message(monkeypatch, caplog):
    """The operator sees the mistake last: no traceback after it, and no reconcile runs before the file is read."""
    from types import SimpleNamespace

    from keyconnect_api import services

    services._register_all()
    names = [n for n, _, _ in services._registry]
    assert names.index("seed") < names.index("reconcile")

    async def ok() -> None: ...

    async def refused() -> None:
        raise seed.SeedError(Path("/etc/keyconnect/seed.yaml"), ["groups[0].name: missing"])

    def leave(code: int) -> None:
        raise SystemExit(code)

    monkeypatch.setattr(services, "_registry", [("a", ok, ok), ("seed", refused, ok)])
    monkeypatch.setattr(services, "_register_all", lambda: None)
    monkeypatch.setattr(services.settings, "load", lambda: SimpleNamespace(database_url="x"))
    monkeypatch.setattr(services.settings, "missing_addresses", lambda s: [])
    monkeypatch.setattr(services.os, "_exit", leave)
    with pytest.raises(SystemExit) as e:
        async with services.lifespan(None):
            pass
    assert e.value.code == 3
    assert caplog.records[-1].getMessage().endswith("groups[0].name: missing") and caplog.records[-1].exc_info is None
