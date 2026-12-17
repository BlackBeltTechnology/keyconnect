"""5.5: `up`/`upgrade` run verify after health; a failed verify runs `down` for every `route-contract` provider
and exits non-zero (no skip option). `verify` alone checks and stops nothing. The edge is the L1 fake edge; its
module hooks record calls and its `logs` hook prints the fake's log file."""

import pytest
from deploytest import module_toml
from fake_edge import Edge

from kcdeploy import cli

EDGE_HOOKS = ("up", "down", "status", "logs")


@pytest.fixture
def edge_setup(tmp_path, make_setup, recording, monkeypatch):
    hook, calls = recording
    log = tmp_path / "edge.log"
    monkeypatch.setenv("KC_EDGE_LOG", str(log))

    def make(edge: Edge):
        extra = "[hooks]\n" + "".join(f'{h} = "hooks/{h}"\n' for h in EDGE_HOOKS)
        p = make_setup(
            {"edge": module_toml("edge", {"route-contract": "edge"}, extra=extra)},
            settings={
                "KEYCONNECT_PUBLIC_URL": f"http://kc.test:{edge.port}",
                "KEYCONNECT_VERIFY_CONNECT": f"127.0.0.1:{edge.port}",
            },
            hooks=EDGE_HOOKS,
        )
        d = tmp_path / "modules" / "edge" / "hooks"
        for h in ("up", "down"):
            (d / h).write_text(hook())
        (d / "status").write_text(hook('echo \'{"healthy": true, "detail": "up"}\''))
        (d / "logs").write_text(hook('cat "$KC_EDGE_LOG" 2>/dev/null; exit 0'))
        return p

    return make, calls, log


def hooks_called(calls) -> list[str]:
    return [c.split()[1] for c in calls()]


def test_up_runs_verify_and_keeps_a_correct_edge(edge_setup, capsys):
    make, calls, log = edge_setup
    with Edge(log_file=log) as e:
        assert cli.main(["up", str(make(e))]) == 0
    out = capsys.readouterr().out
    assert "verify: all 10 rules passed" in out
    assert hooks_called(calls)[:2] == ["up", "status"] and "down" not in hooks_called(calls)


def test_up_with_a_failing_edge_stops_the_edge_and_exits_1(edge_setup, capsys):
    make, calls, log = edge_setup
    with Edge(broken=frozenset({"forward-management"}), log_file=log) as e:
        assert cli.main(["up", str(make(e))]) == 1
    cap = capsys.readouterr()
    assert "FAIL  management-paths" in cap.out and "POST /key/generate" in cap.out
    assert "management-paths" in cap.err
    assert hooks_called(calls)[-1] == "down"


def test_verify_alone_reports_and_stops_nothing(edge_setup, capsys):
    make, calls, log = edge_setup
    with Edge(broken=frozenset({"open-internal"}), log_file=log) as e:
        assert cli.main(["verify", str(make(e))]) == 1
    assert "FAIL  internal-paths" in capsys.readouterr().out
    assert "down" not in hooks_called(calls) and "up" not in hooks_called(calls)


def test_upgrade_without_backup_needs_the_flag_then_runs_up_and_verify(edge_setup, capsys):
    make, _, log = edge_setup
    with Edge(log_file=log) as e:
        p = str(make(e))
        assert cli.main(["upgrade", p]) == 1
        assert "--no-backup" in capsys.readouterr().err
        assert cli.main(["upgrade", p, "--no-backup"]) == 0
    assert "verify: all 10 rules passed" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["up", "--skip-verify"], ["verify", "--no-backup"]])
def test_unknown_options_are_usage_errors(edge_setup, argv, capsys):
    make, _, log = edge_setup
    with Edge(log_file=log) as e:
        assert cli.main([argv[0], str(make(e)), *argv[1:]]) == 2
    assert f"unknown option '{argv[1]}'" in capsys.readouterr().err


def test_up_without_an_edge_module_skips_verify(tmp_path, make_setup, recording, capsys):
    """A setup with no route-contract provider (infrastructure deployed before KeyConnect, CI fixtures) has no
    edge to verify: up says so and succeeds."""
    hook, calls = recording
    p = make_setup({"db": module_toml("db", {"db.url": "x"}, extra='[hooks]\nup = "hooks/up"\n')}, hooks=("up",))
    (tmp_path / "modules/db/hooks/up").write_text(hook())
    assert cli.main(["up", str(p)]) == 0
    assert "no module provides route-contract" in capsys.readouterr().out
    assert [c.split()[1] for c in calls()] == ["up"]


def test_export_runs_each_modules_export_hook_into_the_directory(tmp_path, make_setup, recording):
    """`export <setup> <dir>`: every module with an `export` hook writes its resolved runtime configuration to
    <dir> (restore-check builds its throwaway stack from it); nothing starts."""
    hook, calls = recording
    p = make_setup(
        {
            "a": module_toml("a", {"a.x": "1"}, extra='[hooks]\nexport = "hooks/export"\nup = "hooks/up"\n'),
            "b": module_toml("b", {"b.x": "1"}),
        },
        hooks=("export", "up"),
    )
    (tmp_path / "modules/a/hooks/export").write_text(hook('echo "{}" > "$1/$KC_DEPLOY_MODULE.json"'))
    out = tmp_path / "out"
    assert cli.main(["export", str(p), str(out)]) == 0
    assert (out / "a.json").exists() and [c.split()[1] for c in calls()] == ["export"]
