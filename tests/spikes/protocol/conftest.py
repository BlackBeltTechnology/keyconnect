"""Protocol spikes (2.6-2.9, 2.14): stack fixtures + pi driver + hook probe reader. Needs ops/compose.spike-2.yaml."""

import json
import pathlib
import subprocess
import sys
import uuid

import pytest
import redis
from kcfixtures import *  # noqa: F403
from kcstack import FAKE_INTERNAL, REDIS_KC_PORT, ROOT

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))  # kcspike helpers
CONFORMANCE = ROOT / "tests" / "conformance"
CAPTURES = HERE / "captures"


def pytest_configure(config):
    config.addinivalue_line("markers", "spike: spike evidence test (tasks.md group 2)")


@pytest.fixture
def pi_client():
    """Runs tests/conformance/pi_client.mjs (pi-ai 1.5.2 complete()); returns (exit_ok, message|stderr)."""

    def run(**payload):
        out = subprocess.run(
            ["node", str(CONFORMANCE / "pi_client.mjs")],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=90,
            cwd=CONFORMANCE,
            check=False,
        )
        if out.returncode != 0:
            return False, out.stderr[-800:]
        return True, json.loads(out.stdout)

    return run


class Probe:
    KEY = "kc:spike:hooks"

    def __init__(self):
        self.r = redis.Redis(host="127.0.0.1", port=REDIS_KC_PORT)

    def reset(self):
        self.r.delete(self.KEY, "kc:spike:guard", "kc:spike:strip")

    def events(self) -> list[dict]:
        return [json.loads(x) for x in self.r.lrange(self.KEY, 0, -1)]

    def hooks(self) -> list[str]:
        return [e["hook"] for e in self.events()]

    def guard(self, mode):
        """False = off, True/"event" = dialect error event, "raise" = raise in every dialect."""
        self.r.set("kc:spike:guard", {True: "event", False: "0"}.get(mode, mode))

    def strip(self, *fields: str):
        self.r.set("kc:spike:strip", ",".join(fields))


@pytest.fixture
def probe(stack):
    p = Probe()
    p.reset()
    yield p
    p.reset()


@pytest.fixture
def deploy(litellm_admin):
    """deploy("openai/gpt-5.1") -> model_name of a new deployment on replica A pointing at the fake provider.

    Real model ids are used so LiteLLM's model map knows their capabilities (supports_reasoning etc.).
    """
    made = []

    def make(model: str) -> str:
        name = f"spk-{uuid.uuid4().hex[:8]}"
        base = FAKE_INTERNAL.removesuffix("/v1") if model.startswith("anthropic/") else FAKE_INTERNAL
        r = litellm_admin["a"].post(
            "/model/new",
            json={
                "model_name": name,
                "litellm_params": {"model": model, "api_base": base, "api_key": "fake"},
                "model_info": {"id": name},
            },
        )
        r.raise_for_status()
        made.append(name)
        return name

    yield make
    for name in made:
        litellm_admin["a"].post("/model/delete", json={"id": name})


@pytest.fixture
def save_capture():
    """save_capture(name, data) writes tests/spikes/protocol/captures/<name>.json (request evidence)."""

    def save(name: str, data) -> None:
        CAPTURES.mkdir(exist_ok=True)
        (CAPTURES / f"{name}.json").write_text(json.dumps(data, indent=2, sort_keys=True, default=str) + "\n")

    return save
