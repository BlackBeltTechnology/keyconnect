"""3.8: the extension-point boundary is documented: every `CustomLogger` hook the plugin overrides and the routing
strategy are listed in docs/research/litellm-extension-points.md, every internal touchpoint in docs/architecture.md
section 5."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("kc_touchpoints", Path(__file__).with_name("test_touchpoints.py"))
assert _spec is not None and _spec.loader is not None
_tp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_tp)
TOUCHPOINTS, _overridden_hooks = _tp.TOUCHPOINTS, _tp._overridden_hooks
ROOT = Path(__file__).resolve().parents[4]
RESEARCH = (ROOT / "docs/research/litellm-extension-points.md").read_text()
ARCH = (ROOT / "docs/architecture.md").read_text()


def test_every_hook_is_in_the_research_doc():
    hooks = [*_overridden_hooks(), "log_post_api_call", "async_get_available_deployment", "get_available_deployment"]
    assert [h for h in hooks if f"`{h}`" not in RESEARCH] == []


def test_every_internal_touchpoint_is_in_the_architecture_doc():
    section = ARCH.split("## 5.", 1)[1].split("\n## ", 1)[0]
    assert [n for _, n in TOUCHPOINTS if n not in section] == []
