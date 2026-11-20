"""Constants and helpers shared by L2 tests (import as `from kcstack import ...`)."""

import contextlib
import os
import pathlib
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPOSE = [
    "docker",
    "compose",
    "-f",
    str(ROOT / "ops/compose.yaml"),
    "-f",
    str(ROOT / "ops/compose.test.yaml"),
    "--profile",
    "replicas",
]
_E = os.environ.get
PROXY = _E("KC_BASE_URL", f"http://localhost:{_E('KEYCONNECT_HTTP_PORT', '8480')}")
LITELLM = {
    "a": f"http://127.0.0.1:{_E('KC_PORT_LITELLM_A', '14000')}",
    "b": f"http://127.0.0.1:{_E('KC_PORT_LITELLM_B', '14001')}",
}
FAKE = f"http://127.0.0.1:{_E('KC_PORT_FAKE', '19000')}"
REDIS_KC_PORT = int(_E("KC_PORT_REDIS_KC", "16379"))
KEYCLOAK_ADMIN = f"http://127.0.0.1:{_E('KC_PORT_KEYCLOAK', '18081')}/auth"
FAKE_INTERNAL = "http://fake-provider:9000/v1"


def wait_until(predicate, timeout: float = 30, interval: float = 0.5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


# Image tag of the stack under test (`ops/test-stack.sh env N` exports sN; plain compose builds `dev`).
IMAGE_TAG = _E("KC_IMAGE_TAG", "dev")
PROJECT = _E("COMPOSE_PROJECT_NAME", "keyconnect")


def replica_class():
    """tests/conformance `Replica` (throwaway clone of the slot's LiteLLM container), loaded by path."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("kc_replica", ROOT / "tests/conformance/replica.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Replica


def api_replicas() -> list[str]:
    """Running keyconnect-api services of this stack: `keyconnect-api`, plus `api-b` under the `api-replica`
    profile (CI runs it). A test that takes "the api" down stops all of them."""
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
    return [s for s in ("keyconnect-api", "api-b") if s in out]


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
