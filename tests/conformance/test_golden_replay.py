"""Conformance (protocol-conformance "Golden fixtures from real clients", "Ignorable Responses-only fields allowlist"):
golden fixtures of pi's exact request shapes for every family (4.16, part of 4.2). `fixtures/golden/<client>-<family>
.json` holds what the provider received for the client's turn-1 tool request and the message the client made of the
answer; a replay through the gateway must produce both again (`golden.check_replay` lists every differing field).
Re-record after a deliberate change with `KC_GOLDEN_RECORD=1` and review the diff."""

import json
import os
import pathlib
import re

import pytest
from golden import check_replay
from kcstack import PROXY
from test_families import FAMILIES, TOOLS

GOLDEN = pathlib.Path(__file__).parent / "fixtures" / "golden"
RECORD = os.environ.get("KC_GOLDEN_RECORD") == "1"
CLIENTS = {"pi": sorted(FAMILIES)}
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
VOLATILE = {"timestamp", "responseId", "duration", "durationMs"}


def normalize(x, tag: str):
    """Stable form: the world's random tag -> `TAG`, ids LiteLLM's bridge mints (`rs_<uuid>`) -> `UUID`, volatile
    client fields dropped."""
    text = re.sub(rf"\b[\w-]*{tag}\b", lambda m: m.group(0).replace(tag, "TAG"), json.dumps(x))
    text = UUID.sub("UUID", text)
    return _drop(json.loads(text))


def _drop(x):
    if isinstance(x, dict):
        return {k: _drop(v) for k, v in x.items() if k not in VOLATILE}
    if isinstance(x, list):
        return [_drop(v) for v in x]
    return x


def test_every_family_has_a_golden_fixture():
    # 4.16 (E181): a golden fixture exists for every family in the family list (no stack)
    missing = [f"{c}-{f}" for c, fams in CLIENTS.items() for f in fams if not (GOLDEN / f"{c}-{f}.json").exists()]
    assert not missing, f"no golden fixture for {missing} (record with KC_GOLDEN_RECORD=1)"


@pytest.mark.parametrize("family", CLIENTS["pi"])
def test_pi_golden_replay(kc, fake, pi_client, family):
    # 4.2 / 4.16: pi's turn-1 tool request per family: the provider request and pi's message equal the fixture
    ben = kc.user("ben", "platform")
    aid, first = FAMILIES[family](kc, fake)
    if first is not None:
        fake.set(aid, sse=first)
    context = {
        "systemPrompt": "Be brief.",
        "messages": [{"role": "user", "content": "Look it up.", "timestamp": 0}],
        "tools": TOOLS,
    }
    message = pi_client(
        api="openai-responses", baseUrl=f"{PROXY}/v1", apiKey=kc.key(ben), modelId=kc.model, context=context
    )
    (up,) = [r for r in fake.requests() if not r["path"].startswith("/v1internal:loadCodeAssist")]
    actual = normalize({"path": up["path"], "upstream": up["body"], "message": message}, kc.tag)
    path = GOLDEN / f"pi-{family}.json"
    if RECORD:
        GOLDEN.mkdir(exist_ok=True)
        path.write_text(json.dumps({"client": "pi", "pi_ai": "1.5.2", **actual}, indent=1, sort_keys=True) + "\n")
    expected = json.loads(path.read_text())
    check_replay(path.name, {k: expected[k] for k in actual}, actual)
