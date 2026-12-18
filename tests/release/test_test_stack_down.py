"""ops/test-stack.sh N down [-v] removes everything the slot started, including the services of an L2 overlay
(KC_OVERLAY, or the overlay remembered from `up`): no container, volume or network of keyconnect-sN stays behind.

Runs the real script in a copy of the repository layout with a fake `deploy.sh` (it downs the exported compose
files only, like the real one) and a fake `docker` that keeps the slot's containers, volumes and network in a state
file: a volume or network still in use by a container cannot be removed, as in Docker."""

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P = "keyconnect-s2"

FAKE_DOCKER = r"""#!/usr/bin/env python3
import json, os, re, sys
state_file = os.environ["KC_FAKE_STATE"]
st = json.load(open(state_file))
args = sys.argv[1:]
open(os.environ["LOG"], "a").write(" ".join(args) + "\n")

def services(files):
    out = set()
    for f in files:
        top = None
        for line in open(f):
            if re.match(r"^[a-z]", line):
                top = line.split(":")[0]
            m = re.match(r"^  ([a-z0-9-]+):\s*$", line)
            if top == "services" and m:
                out.add(m.group(1))
    return out

def save():
    json.dump(st, open(state_file, "w"))

if args[0] == "compose":
    files = [args[i + 1] for i, a in enumerate(args) if a == "-f"]
    if "down" in args:
        gone = services(files)
        # --remove-orphans: also the project's containers of services not in these files
        st["containers"] = [] if "--remove-orphans" in args else [c for c in st["containers"] if c not in gone]
        if "-v" in args or "--volumes" in args:
            st["volumes"] = []
        if not st["containers"]:
            st["network"] = False
        save()
    sys.exit(0)
if args[:2] == ["ps", "-aq"]:
    print("\n".join(st["containers"]))
    sys.exit(0)
if args[:2] == ["rm", "-f"]:
    st["containers"] = [c for c in st["containers"] if c not in args[2:]]
    save()
    sys.exit(0)
if args[:2] == ["volume", "ls"]:
    print("\n".join(st["volumes"]))
    sys.exit(0)
if args[:2] == ["volume", "rm"]:
    if st["containers"]:
        print("Error response from daemon: volume is in use", file=sys.stderr)
        sys.exit(1)
    st["volumes"] = [v for v in st["volumes"] if v not in args[2:]]
    save()
    sys.exit(0)
if args[:2] == ["network", "rm"]:
    if st["containers"]:
        print("Error response from daemon: network has active endpoints", file=sys.stderr)
        sys.exit(1)
    st["network"] = False
    save()
    sys.exit(0)
sys.exit(0)
"""

# deploy.sh down: `docker compose down` of the exported files only (it knows nothing of the overlay)
FAKE_DEPLOY = """#!/bin/sh
[ "$1" = down ] || exit 0
files=""
for f in "$KC_STACK_COMPOSE_DIR"/*.yaml; do files="$files -f $f"; done
# shellcheck disable=SC2086
exec docker compose -p "$KEYCONNECT_COMPOSE_PROJECT" $files down
"""

BASE = "services:\n  api:\n    image: x\n  redis-kc:\n    image: x\nvolumes:\n  pg:\n"
OVERLAY = "services:\n  fake-oauth:\n    image: x\n  litellm-fault:\n    image: x\nvolumes:\n  fake-data:\n"


def slot(tmp_path: Path, remembered: bool = False) -> tuple[Path, dict]:
    repo = tmp_path / "repo"
    (repo / "ops").mkdir(parents=True)
    shutil.copy(ROOT / "ops/test-stack.sh", repo / "ops/test-stack.sh")
    (repo / "ops/.env").write_text("LITELLM_MASTER_KEY=sk-test\n")
    (repo / "ops/deploy.sh").write_text(FAKE_DEPLOY)
    (repo / "ops/deploy.sh").chmod(0o755)
    (repo / "docs/deploy/examples/test").mkdir(parents=True)
    (repo / "docs/deploy/examples/test/setup.toml").write_text("")
    (repo / "tests/integration").mkdir(parents=True)
    (repo / "tests/integration/accounts_compose.yaml").write_text(OVERLAY)
    exported = repo / f".kc-stack/{P}"
    exported.mkdir(parents=True)
    (exported / "compose.yaml").write_text(BASE)
    if remembered:
        (repo / f".kc-stack/{P}.overlay").write_text("tests/integration/accounts_compose.yaml\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(FAKE_DOCKER)
    (bin_dir / "docker").chmod(0o755)
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps(
            {
                "containers": ["api", "redis-kc", "fake-oauth", "litellm-fault"],
                "volumes": [f"{P}_pg", f"{P}_fake-data"],
                "network": True,
            }
        )
    )
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "LOG": str(tmp_path / "log"),
        "KC_FAKE_STATE": str(state),
        "KEYCONNECT_PYTHON": "python3",
    }
    env.pop("KC_OVERLAY", None)
    return repo, env


def down(repo: Path, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["sh", str(repo / "ops/test-stack.sh"), "2", "down", *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def state(env: dict) -> dict:
    return json.loads(Path(env["KC_FAKE_STATE"]).read_text())


def test_down_v_with_kc_overlay_removes_the_overlays_containers_volume_and_network(tmp_path):
    repo, env = slot(tmp_path)
    r = down(repo, {**env, "KC_OVERLAY": "tests/integration/accounts_compose.yaml"}, "-v")
    assert r.returncode == 0, r.stderr
    assert state(env) == {"containers": [], "volumes": [], "network": False}
    assert not (repo / f".kc-stack/{P}").exists() and not (repo / f".kc-stack/{P}.overlay").exists()


def test_down_v_uses_the_overlay_remembered_from_up(tmp_path):
    repo, env = slot(tmp_path, remembered=True)
    r = down(repo, env, "-v")
    assert r.returncode == 0, r.stderr
    assert state(env) == {"containers": [], "volumes": [], "network": False}


def test_down_without_v_removes_the_overlays_containers_and_keeps_the_volumes(tmp_path):
    repo, env = slot(tmp_path)
    r = down(repo, {**env, "KC_OVERLAY": "tests/integration/accounts_compose.yaml"})
    assert r.returncode == 0, r.stderr
    s = state(env)
    assert s["containers"] == [] and s["volumes"] == [f"{P}_pg", f"{P}_fake-data"]
    assert (repo / f".kc-stack/{P}").exists()  # the exported files stay for a later `up`
