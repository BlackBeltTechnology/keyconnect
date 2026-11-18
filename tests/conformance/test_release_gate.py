"""Listed families gated on chat completions (E185 / 4.20): Kimi listed with responses fail + chat pass is not
blocked; listed with both failing is blocked; unlisted with responses failing is blocked."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from release_gate import blockers

OK = {"claude": {"responses": "pass", "chat": "pass"}}


@pytest.mark.parametrize(
    "kimi, listed, blocked",
    [
        ({"responses": "fail", "chat": "pass"}, {"kimi"}, []),
        ({"responses": "fail", "chat": "fail"}, {"kimi"}, ["kimi: chat run fail"]),
        ({"responses": "fail", "chat": "pass"}, set(), ["kimi: responses run fail"]),
    ],
    ids=["listed-chat-pass", "listed-chat-fail", "unlisted"],
)
def test_gate(kimi, listed, blocked):
    assert blockers({**OK, "kimi": kimi}, listed) == blocked


def test_cli_exit_code(tmp_path):
    res, lst = tmp_path / "r.json", tmp_path / "l.json"
    res.write_text(json.dumps({**OK, "kimi": {"responses": "fail", "chat": "fail"}}))
    lst.write_text(json.dumps(["kimi"]))
    gate = Path(__file__).with_name("release_gate.py")
    p = subprocess.run([sys.executable, str(gate), str(res), str(lst)], capture_output=True, text=True, check=False)
    assert p.returncode == 1 and "kimi: chat run fail" in p.stdout
