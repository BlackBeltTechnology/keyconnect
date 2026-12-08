"""3.3 + 3.6: CLI setup argument, `check` (preflight only) and `plan` (no hook), secrets masked."""

import pathlib

import pytest
from deploytest import module_toml

from kcdeploy import cli

HOOKS_TOML = '[hooks]\npreflight = "hooks/preflight"\nup = "hooks/up"\ndown = "hooks/down"\n'


@pytest.fixture
def setup_with_hooks(tmp_path, make_setup, recording):
    hook, _ = recording
    extra = "[settings.PG_PASSWORD]\nrequired = true\nsecret = true\n" + HOOKS_TOML
    p = make_setup(
        {
            "db": module_toml("db", {"db.url": "postgresql://kc:${PG_PASSWORD}@db:5432/kc"}, extra=extra),
            "api": module_toml("api", {"api.url": "http://api:8000"}, requires=("db.url",), extra=HOOKS_TOML),
        },
        env="PG_PASSWORD=very-secret-pw\n",
    )
    for d in (tmp_path / "modules").iterdir():
        for h in ("preflight", "up", "down"):
            f = d / "hooks" / h
            f.parent.mkdir(exist_ok=True)
            f.write_text(hook())
            f.chmod(0o755)
    return p


@pytest.mark.parametrize("command", ["check", "plan", "up", "status"])
def test_command_without_setup_names_the_argument(command, capsys):
    assert cli.main([command]) == 2
    err = capsys.readouterr().err
    assert "<setup.toml>" in err and "docs/deploy/examples" in err


def test_setup_error_exits_1_with_the_message(tmp_path, capsys):
    assert cli.main(["check", str(tmp_path / "nope.toml")]) == 1
    assert "no setup file" in capsys.readouterr().err


def test_plan_runs_no_hook_and_masks_secrets(setup_with_hooks, recording, capsys):
    _, calls = recording
    assert cli.main(["plan", str(setup_with_hooks)]) == 0
    out = capsys.readouterr().out
    assert calls() == []
    assert "very-secret-pw" not in out
    assert "postgresql://kc:****@db:5432/kc" in out
    assert out.index("db") < out.index("api")  # start order


def test_check_runs_only_preflight(setup_with_hooks, recording, capsys):
    _, calls = recording
    assert cli.main(["check", str(setup_with_hooks)]) == 0
    assert calls() == ["db preflight ", "api preflight "]
    assert "very-secret-pw" not in capsys.readouterr().out


def test_check_fails_on_a_failing_preflight(setup_with_hooks, recording, capsys):
    hook, _ = recording
    f = pathlib.Path(setup_with_hooks).parent / "modules" / "api" / "hooks" / "preflight"
    f.write_text(hook('echo "cannot reach db.corp.internal (KEYCONNECT_DATABASE_URL)" >&2; exit 1'))
    assert cli.main(["check", str(setup_with_hooks)]) == 1
    err = capsys.readouterr().err
    assert "api" in err and "preflight" in err and "KEYCONNECT_DATABASE_URL" in err


def test_plan_lists_published_ports(make_setup, capsys):
    p = make_setup(
        {
            "edge": module_toml("edge", {"route-contract": "edge"}, extra="").replace(
                "[module]\n", '[module]\npublishes = ["127.0.0.1:${PORT}"]\n'
            )
            + '[settings.PORT]\ndefault = "8480"\n'
        }
    )
    assert cli.main(["plan", str(p)]) == 0
    assert "127.0.0.1:8480 (edge)" in capsys.readouterr().out


def test_cli_down_status_backup(tmp_path, make_setup, recording, capsys):
    hook, calls = recording
    p = make_setup(
        {
            "a": module_toml(
                "a", extra='[hooks]\ndown = "hooks/down"\nstatus = "hooks/status"\nbackup = "hooks/backup"\n'
            )
        },
        hooks=("down", "status", "backup"),
    )
    d = tmp_path / "modules" / "a" / "hooks"
    (d / "down").write_text(hook())
    (d / "backup").write_text(hook())
    (d / "status").write_text(hook('echo \'{"healthy": false, "detail": "stopped"}\''))
    assert cli.main(["down", str(p)]) == 0
    assert cli.main(["backup", str(p)]) == 0
    assert cli.main(["status", str(p)]) == 1
    assert "UNHEALTHY  a: stopped" in capsys.readouterr().out
    assert calls() == ["a down ", "a backup ", "a status "]
