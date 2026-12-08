"""L2 (modular-server-deployment 5.3/5.4/5.5): every edge route-contract check of `ops/deploy` (kcdeploy.verify) passes
against the running stack's edge, and a deliberately broken edge (a throwaway Caddy on the stack network that
forwards `/key/*`, logs query strings and sends the admin hosts straight to LiteLLM) fails each rule it breaks.
Edge logs via `docker compose logs --since` / `docker logs --since`; the gate-down probe stops keyconnect-api and
this test restarts it (test-slot stacks only)."""

import datetime
import os
import re
import socket
import subprocess
import time

import pytest
from kcdeploy.verify import Result, run
from kcdeploy.verify.checks import CHECKS, Ctx
from kcdeploy.verify.probe import Target
from kcstack import COMPOSE, PROXY, ROOT, wait_until

API_SERVICES = ("keyconnect-api",)


def _logs_since(since: str):
    def read() -> str:
        time.sleep(1)
        out = subprocess.run(
            [*COMPOSE, "logs", "--no-color", "--since", since, "proxy"], check=False, capture_output=True, text=True
        )
        return out.stdout + out.stderr

    return read


def _api_running() -> bool:
    out = subprocess.run(
        [*COMPOSE, "ps", "--status", "running", "--format", "{{.Service}}"], check=False, capture_output=True, text=True
    )
    return "keyconnect-api" in out.stdout.split()


def _start_api() -> None:
    subprocess.run([*COMPOSE, "up", "-d", "--wait", *API_SERVICES], check=True, capture_output=True)
    wait_until(_api_running, timeout=60)


@pytest.fixture
def gate_down(stack):
    project = os.environ.get("COMPOSE_PROJECT_NAME", "")
    if not project.startswith("keyconnect-s"):  # never stop services of a dev or staging stack
        pytest.fail('stopping keyconnect-api needs a test-slot stack: eval "$(ops/test-stack.sh env N)" first')

    def stop():
        subprocess.run([*COMPOSE, "stop", *API_SERVICES], check=True, capture_output=True)
        return _start_api

    yield stop
    if not _api_running():  # the check failed before restoring
        _start_api()


def test_every_contract_rule_passes_against_the_stack(stack, gate_down):
    host = PROXY.split("://", 1)[1].split(":")[0]
    t = Target(PROXY, f"gateway.{host}", f"kcadmin.{host}")
    since = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    results: list[Result] = run(Ctx(t, _logs_since(since), gate_down))
    assert {r.rule for r in results} == {name for name, _ in CHECKS}
    failed = {r.rule: r.failures for r in results if not r.ok}
    assert not failed, failed


BROKEN_CADDYFILE = """{
\tadmin off
\tauto_https off
}
:80 {
\tlog {
\t\toutput stdout
\t\tformat console
\t}
\t@admin host gateway.localhost kcadmin.localhost
\treverse_proxy @admin litellm:4000
\treverse_proxy /key/* litellm:4000
\treverse_proxy keyconnect-api:8000
}
"""


def _caddy_image() -> str:
    edge = ROOT / "docs/deploy/examples/_shared/modules/edge-caddy/compose.yaml"
    m = re.search(r"^  proxy:\n(?:    .*\n)*?    image: (\S+)", edge.read_text(), re.M)
    assert m, f"proxy image not found in {edge}"
    return m.group(1)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def broken_edge(stack, tmp_path):
    project = os.environ.get("COMPOSE_PROJECT_NAME", "")
    if not project.startswith("keyconnect-s"):
        pytest.fail('the broken edge joins a test-slot stack network: eval "$(ops/test-stack.sh env N)" first')
    (tmp_path / "Caddyfile").write_text(BROKEN_CADDYFILE)
    name, port = f"{project}-broken-edge", _free_port()
    subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)
    subprocess.run(
        [
            *("docker", "run", "-d", "--rm", "--name", name, "--network", f"{project}_default"),
            *("-p", f"127.0.0.1:{port}:80", "-v", f"{tmp_path}/Caddyfile:/etc/caddy/Caddyfile:ro", _caddy_image()),
        ],
        check=True,
        capture_output=True,
    )
    url = f"http://localhost:{port}"
    wait_until(lambda: subprocess.run(["curl", "-s", "-o", "/dev/null", url], check=False).returncode == 0, timeout=30)
    yield name, url
    subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)


def test_broken_edge_fails_each_rule_it_breaks(broken_edge):
    name, url = broken_edge
    since = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def logs() -> str:
        time.sleep(1)
        out = subprocess.run(["docker", "logs", "--since", since, name], check=False, capture_output=True, text=True)
        return out.stdout + out.stderr

    t = Target(url, "gateway.localhost", "kcadmin.localhost")
    failed = {r.rule: r.failures for r in run(Ctx(t, logs)) if not r.ok}
    want = {
        "management-paths": "POST /key/generate",
        "log-redaction": "kc-canary-",
        "admin-gate": "GET /ui/ (Host gateway.localhost",
    }
    for rule, needle in want.items():
        assert rule in failed, (rule, failed)
        assert any(needle in f for f in failed[rule]), (rule, failed[rule])


EDGE_MODULE = """[module]
name = "broken-edge"
requires = []

[provides]
"route-contract" = "broken-edge"

[hooks]
up = "hooks/up"
down = "hooks/down"
status = "hooks/status"
logs = "hooks/logs"
"""
EDGE_HOOKS = {
    "up": 'docker run -d --rm --name "$BE_NAME" --network "$BE_NET" -p "127.0.0.1:$BE_PORT:80"'
    ' -v "$BE_CADDYFILE:/etc/caddy/Caddyfile:ro" "$BE_IMAGE" >/dev/null',
    "down": 'docker rm -f "$BE_NAME" >/dev/null 2>&1 || true',
    "status": 'if curl -s -o /dev/null "http://127.0.0.1:$BE_PORT/"; then echo \'{"healthy": true, "detail": "up"}\';'
    ' else echo \'{"healthy": false, "detail": "not answering"}\'; fi',
    "logs": 'docker logs --since "$1" "$BE_NAME" 2>&1',
}


def test_up_with_a_broken_edge_fails_and_leaves_the_edge_stopped(stack, tmp_path):
    project = os.environ.get("COMPOSE_PROJECT_NAME", "")
    if not project.startswith("keyconnect-s"):
        pytest.fail('the broken edge joins a test-slot stack network: eval "$(ops/test-stack.sh env N)" first')
    (tmp_path / "Caddyfile").write_text(BROKEN_CADDYFILE)
    mod = tmp_path / "modules" / "broken-edge"
    (mod / "hooks").mkdir(parents=True)
    (mod / "module.toml").write_text(EDGE_MODULE)
    for name, body in EDGE_HOOKS.items():
        (mod / "hooks" / name).write_text(f"#!/bin/sh\nset -eu\n{body}\n")
        (mod / "hooks" / name).chmod(0o755)
    port = _free_port()
    (tmp_path / "setup.toml").write_text(
        '[setup]\nname = "broken-edge"\nmodules = ["modules/broken-edge"]\n\n[settings]\n'
        f'KEYCONNECT_PUBLIC_URL = "http://localhost:{port}"\n'
        'KEYCONNECT_LITELLM_ADMIN_HOST = "gateway.localhost"\nKEYCONNECT_KC_ADMIN_HOST = "kcadmin.localhost"\n'
    )
    name = f"{project}-broken-edge"
    env = {
        **os.environ,
        "BE_NAME": name,
        "BE_NET": f"{project}_default",
        "BE_PORT": str(port),
        "BE_CADDYFILE": str(tmp_path / "Caddyfile"),
        "BE_IMAGE": _caddy_image(),
    }
    try:
        r = subprocess.run(
            [str(ROOT / "ops/deploy.sh"), "up", str(tmp_path / "setup.toml")],
            check=False,
            capture_output=True,
            text=True,
            env=env,
            timeout=600,
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert "FAIL  management-paths" in r.stdout and "POST /key/generate" in r.stdout
        assert "edge contract failed" in r.stderr
        running = subprocess.run(["docker", "ps", "-q", "-f", f"name=^{name}$"], check=True, capture_output=True)
        assert running.stdout.strip() == b"", "the broken edge still runs after a failed verify"
    finally:
        subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)
