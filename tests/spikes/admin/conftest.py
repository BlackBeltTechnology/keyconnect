"""Spike fixtures for the admin part: reuse the L2 fixtures (stack, fake, litellm_admin, master_key)."""

from kcfixtures import *  # noqa: F403


def pytest_configure(config):
    config.addinivalue_line("markers", "spike: task-group-2 spike against the pinned LiteLLM")
