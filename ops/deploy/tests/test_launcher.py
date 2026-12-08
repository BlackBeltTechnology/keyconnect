"""3.1: `deploy.sh` launcher and the stdlib-only engine package (design D1)."""

import ast
import pathlib
import subprocess
import sys

OPS = pathlib.Path(__file__).resolve().parents[2]
PKG = OPS / "deploy" / "kcdeploy"
COMMANDS = ("check", "plan", "up", "upgrade", "down", "status", "backup", "verify", "migrate")


def run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["sh", str(OPS / "deploy.sh"), *args], capture_output=True, text=True, env=env, check=False)


def test_no_arguments_lists_the_commands_and_fails():
    r = run()
    assert r.returncode != 0
    for c in COMMANDS:
        assert c in r.stderr


def test_unknown_command_lists_the_commands():
    r = run("deploy-all")
    assert r.returncode != 0
    assert "deploy-all" in r.stderr and all(c in r.stderr for c in COMMANDS)


def test_old_python_gets_an_install_hint(tmp_path):
    fake = tmp_path / "python3"
    fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    r = run("check", env={"PATH": f"{tmp_path}:/usr/bin:/bin", "KEYCONNECT_PYTHON": str(fake)})
    assert r.returncode != 0 and "Python 3.11" in r.stderr


def test_engine_imports_only_the_standard_library():
    allowed = set(sys.stdlib_module_names) | {"kcdeploy", "__future__"}
    for f in PKG.rglob("*.py"):
        for node in ast.walk(ast.parse(f.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for n in names:
                assert n.split(".")[0] in allowed, f"{f.name} imports {n}"
