"""Golden replay diff (E191 / 4.26) and nightly direct-versus-proxy parity (E193 / 4.28) on recorded shapes."""

import copy

import pytest
from golden import check_replay, diff, parity

REASONING = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "sig-A"}
MESSAGE = {"type": "message", "id": "msg_1", "role": "assistant", "content": [{"type": "output_text", "text": "hi"}]}
CALL = {"type": "function_call", "id": "fc_1", "call_id": "c1", "name": "ls", "arguments": "{}"}
GOLDEN = {"output": [REASONING, CALL, MESSAGE], "usage": {"input_tokens": 10, "output_tokens": 5}}


def test_replay_fails_listing_token_count_and_item_order():
    proxied = copy.deepcopy(GOLDEN)
    proxied["usage"]["output_tokens"] = 6
    proxied["output"][1], proxied["output"][2] = proxied["output"][2], proxied["output"][1]
    assert diff(GOLDEN, proxied) == ["output: item order", "usage.output_tokens: 5 != 6"]
    with pytest.raises(AssertionError) as ei:
        check_replay("pi-tool-turn", GOLDEN, proxied)
    assert "output: item order" in str(ei.value) and "usage.output_tokens" in str(ei.value)
    check_replay("pi-tool-turn", GOLDEN, copy.deepcopy(GOLDEN))


def test_parity_ignores_text_but_flags_missing_signature_and_reordered_reasoning():
    direct = [REASONING, {**REASONING, "id": "rs_2"}, MESSAGE]
    other_text = copy.deepcopy(direct)
    other_text[2]["content"][0]["text"] = "hello there"
    assert parity("req-a", direct, other_text) == []  # (a)
    unsigned = copy.deepcopy(direct)
    unsigned[1]["encrypted_content"] = None
    assert parity("req-b", direct, unsigned) == ["req-b: output[1] (reasoning) signature missing on proxy"]  # (b)
    swapped = [MESSAGE, REASONING, {**REASONING, "id": "rs_2"}]
    (flag,) = parity("req-c", direct, swapped)  # (c)
    assert flag.startswith("req-c: item order")
