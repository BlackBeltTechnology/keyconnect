"""Constants and helpers shared by L2 tests (import as `from kcstack import ...`)."""

import os
import pathlib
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
PROXY = os.environ.get("KC_BASE_URL", "http://localhost:8480")
LITELLM = {"a": "http://127.0.0.1:14000", "b": "http://127.0.0.1:14001"}
FAKE = "http://127.0.0.1:19000"
FAKE_INTERNAL = "http://fake-provider:9000/v1"


def wait_until(predicate, timeout: float = 30, interval: float = 0.5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False
