"""Conformance fixtures: reuse the L2 stack fixtures and add a driver for pi's own client."""

import json
import pathlib
import subprocess
import sys

import pytest
from kcfixtures import *  # noqa: F403  (stack, master_key, fake, fake_deployment, litellm_admin, clock)

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))  # schema_coverage + shared shapes for the meta-test (importlib mode)


@pytest.fixture
def recorded():
    """recorded(name, model) -> the recorded stream in fixtures/<name> with the model id substituted."""

    def load(name: str, model: str) -> list[dict]:
        return json.loads((HERE / "fixtures" / name).read_text().replace('"MODEL"', json.dumps(model)))["sse"]

    return load


@pytest.fixture
def pi_client():
    """pi_client(api=..., baseUrl=..., apiKey=..., modelId=..., context=...) -> AssistantMessage dict."""

    def run(**payload) -> dict:
        out = subprocess.run(
            ["node", str(HERE / "pi_client.mjs")],
            input=json.dumps(payload),
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
            cwd=HERE,
        )
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout)

    return run
