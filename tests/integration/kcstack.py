"""Constants and helpers shared by L2 tests (import as `from kcstack import ...`)."""

import contextlib
import os
import pathlib
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
_E = os.environ.get
# The stack is a slot of ops/test-stack.sh (the `test` example deployed with deploy.sh, modular-server-deployment):
# COMPOSE = `ops/test-stack.sh N`, which runs compose over the slot's exported module configs. The trailing (inactive)
# profile keeps the shape tests rely on: [*COMPOSE[:-2], "-f", overlay, *COMPOSE[-2:]]. Slot from COMPOSE_PROJECT_NAME
# (`eval "$(ops/test-stack.sh env N)"`), default 0.
SLOT = _E("COMPOSE_PROJECT_NAME", "keyconnect-s0").rsplit("-s", 1)[-1]
COMPOSE = [str(ROOT / "ops/test-stack.sh"), SLOT, "--profile", "replicas"]
STACK_UP = [str(ROOT / "ops/test-stack.sh"), SLOT, "up", "--build"]
STACK_DOWN = [str(ROOT / "ops/test-stack.sh"), SLOT, "down", "-v"]
PROXY = _E("KC_BASE_URL", f"http://localhost:{_E('KEYCONNECT_HTTP_PORT', '8480')}")
LITELLM = {
    "a": f"http://127.0.0.1:{_E('KC_PORT_LITELLM_A', '14000')}",
    "b": f"http://127.0.0.1:{_E('KC_PORT_LITELLM_B', '14001')}",
}
FAKE = f"http://127.0.0.1:{_E('KC_PORT_FAKE', '19000')}"
REDIS_KC_PORT = int(_E("KC_PORT_REDIS_KC", "16379"))
KEYCLOAK_ADMIN = f"http://127.0.0.1:{_E('KC_PORT_KEYCLOAK', '18081')}/auth"
FAKE_INTERNAL = "http://fake-provider:9000/v1"


def with_env(compose: list[str], service: str, env: dict[str, str]) -> list[str]:
    """`compose` plus an override file setting `env` on `service`. Works for a deploy.sh slot, whose exported
    configs are already interpolated (a changed process environment would not reach the container), and for
    the legacy compose files alike."""
    import json
    import tempfile

    with tempfile.NamedTemporaryFile("w", suffix=".yaml", prefix="kc-env-", delete=False) as f:
        json.dump({"services": {service: {"environment": env}}}, f)
    return [*compose[:-2], "-f", f.name, *compose[-2:]]


def wait_until(predicate, timeout: float = 30, interval: float = 0.5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


# Image tag of the stack under test (`ops/test-stack.sh env N` exports sN; plain compose builds `dev`).
IMAGE_TAG = _E("KC_IMAGE_TAG", "dev")
PROJECT = _E("COMPOSE_PROJECT_NAME", "keyconnect-s0")


def replica_class():
    """tests/conformance `Replica` (throwaway clone of the slot's LiteLLM container), loaded by path."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("kc_replica", ROOT / "tests/conformance/replica.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Replica


def api_replicas() -> list[str]:
    """Running keyconnect-api services of this stack: `keyconnect-api`, plus `api-b` (and `api-c` with the websec
    replicas overlay) under the `api-replica` profile. A test that takes "the api" down stops all of them."""
    out = subprocess.run(
        [
            "docker",
            "ps",
            "--filter",
            f"label=com.docker.compose.project={PROJECT}",
            "--format",
            '{{.Label "com.docker.compose.service"}}',
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return [s for s in ("keyconnect-api", "api-b", "api-c") if s in out]


@contextlib.contextmanager
def other_api_replicas_paused():
    """`api-b` (when it runs) paused, so its background loops (catalog reconcile, map reload) cannot race a probe
    that runs inside `keyconnect-api`."""
    others = [s for s in api_replicas() if s != "keyconnect-api"]
    if others:
        subprocess.run([*COMPOSE, "pause", *others], cwd=ROOT, check=True, capture_output=True)
    try:
        yield
    finally:
        if others:
            subprocess.run([*COMPOSE, "unpause", *others], cwd=ROOT, check=True, capture_output=True)
