"""Spike fixtures for the router part (tasks 2.1-2.5).

Needs the slot stack started with the spike overlay ops/compose.spike-1.yaml (loads kc_spike_router.py into both
LiteLLM replicas and serves tests/spikes/router/.map at LITELLM_MODEL_COST_MAP_URL):

    uv run python tests/spikes/router/mapgen.py
    eval "$(ops/test-stack.sh env 1)"
    docker compose -f ops/compose.yaml -f ops/compose.test.yaml -f ops/compose.spike-1.yaml --profile replicas \
        up -d --wait --build
    KC_STACK_UP=1 uv run pytest tests/spikes/router -m spike -s
"""

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from kcfixtures import *  # noqa: F403
from routerlib import Deployments, Spike


def pytest_configure(config):
    config.addinivalue_line("markers", "spike: task-group-2 spike against the pinned LiteLLM")


@pytest.fixture
def spike(stack):
    s = Spike()
    s.reset()
    yield s
    s.reset()


@pytest.fixture
def deployments(litellm_admin):
    d = Deployments(litellm_admin)
    yield d
    d.cleanup()
