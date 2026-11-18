"""Served model map contract: sentinel, plugin boot check, model-map-init extraction (gateway-runtime D3)."""

import hashlib
import json
import sys

import pytest
from keyconnect_plugin import hooks, servedmap


def test_check_accepts_only_a_map_with_the_sentinel():
    assert servedmap.check({"gpt-4o": {}, servedmap.KEY: servedmap.sentinel("v7")}) == "v7"
    with pytest.raises(servedmap.ServedMapMissing, match="served model map is missing"):
        servedmap.check({"gpt-4o": {}})


def test_plugin_refuses_to_boot_without_the_served_map(monkeypatch, caplog):
    """LiteLLM on its bundled map (no kc_map_version): logged as missing and raised, LiteLLM does not start."""
    import litellm

    monkeypatch.setitem(sys.modules, "litellm.proxy.proxy_server", object())
    monkeypatch.setattr(litellm, "model_cost", {"gpt-4o": {}})
    with pytest.raises(servedmap.ServedMapMissing):
        hooks.check_served_map()
    assert "served model map is missing" in caplog.text
    monkeypatch.setattr(litellm, "model_cost", {servedmap.KEY: servedmap.sentinel("v1")})
    assert hooks.check_served_map() == "v1"


def test_digest_key_is_path_safe():
    img = "ghcr.io/berriai/litellm@sha256:abc123"
    assert servedmap.digest_of(img) == "sha256-abc123"


def test_extract_keys_by_digest_and_rollback_restores_that_digest(tmp_path):
    """3.41 (file half): D1, D2, back to D1 -> two paths; D1's file equals D1's bundled map."""
    src1, src2 = tmp_path / "d1.json", tmp_path / "d2.json"
    src1.write_text(json.dumps({"a": {"input_cost_per_token": 1}}))
    src2.write_text(json.dumps({"a": {"input_cost_per_token": 2}}))
    out = tmp_path / "maps"
    servedmap.extract(out, "sha256-d1", src1)
    servedmap.extract(out, "sha256-d2", src2)
    servedmap.extract(out, "sha256-d1", src1)
    assert sorted(p.name for p in out.iterdir() if p.is_dir()) == ["sha256-d1", "sha256-d2"]
    assert (out / "sha256-d1" / "base.json").read_bytes() == src1.read_bytes()
    cur = json.loads((out / "current.json").read_text())
    assert cur == {"digest": "sha256-d1", "sha256": hashlib.sha256(src1.read_bytes()).hexdigest()}


def test_bundled_map_of_the_pinned_litellm_exists():
    assert servedmap.bundled_path().is_file()


def test_main_needs_the_image(monkeypatch, tmp_path):
    monkeypatch.delenv("KC_LITELLM_IMAGE", raising=False)
    assert servedmap.main([str(tmp_path)]) == 1
    monkeypatch.setenv("KC_LITELLM_IMAGE", "x@sha256:ff")
    assert servedmap.main([str(tmp_path)]) == 0
    assert (tmp_path / "sha256-ff" / "base.json").is_file()
