"""Spike 2.15: the Tauri updater endpoint is set at runtime (design D15).

Runs the throwaway spike app (tests/spikes/tauri/app) in KC_SPIKE_MODE=update-check against a
fake update endpoint. Build first:
  CARGO_TARGET_DIR=/tmp/kc-tauri-target cargo build --manifest-path tests/spikes/tauri/app/src-tauri/Cargo.toml
Skips when the binary is absent.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # --import-mode=importlib
from update_server import make_server

pytestmark = pytest.mark.spike

BIN = Path(os.environ.get("KC_SPIKE_TAURI_BIN", "/tmp/kc-tauri-target/debug/kc-tauri-spike")).resolve()
# resolve(): tauri current_exe() rejects a symlinked path (macOS /tmp -> /private/tmp)


def run_check(server_url: str, target: str | None = None, mode: str = "update-check") -> str:
    env = {**os.environ, "KC_SPIKE_MODE": mode, "KC_SPIKE_SERVER": server_url}
    if target:
        env["KC_SPIKE_TARGET"] = target
    proc = subprocess.run(check=False, args=[str(BIN)], env=env, capture_output=True, text=True, timeout=60)
    return proc.stdout + proc.stderr


@pytest.fixture
def need_bin():
    if not BIN.exists():
        pytest.skip(f"spike binary not built: {BIN}")


@pytest.mark.parametrize("mode", ["dynamic", "static"])
def test_runtime_endpoint_is_used_and_templated(need_bin, mode):
    srv, reqs = make_server(mode)
    try:
        out = run_check(f"http://127.0.0.1:{srv.server_port}")
    finally:
        srv.shutdown()
    assert "SPIKE update available version=0.1.0" in out, out
    assert len(reqs) == 1, reqs
    path = reqs[0]["path"]
    # {{target}}/{{arch}}/{{current_version}} are substituted by the plugin
    assert "{{" not in path and "%7B" not in path, path
    assert "/0.0.0" in path, path
    assert reqs[0]["app"] == "0.0.0"


def test_server_204_means_no_update(need_bin):
    srv, _ = make_server("none")
    try:
        out = run_check(f"http://127.0.0.1:{srv.server_port}")
    finally:
        srv.shutdown()
    assert "SPIKE no update" in out, out


def test_older_release_is_refused_by_default(need_bin):
    srv, _ = make_server("older")
    try:
        out = run_check(f"http://127.0.0.1:{srv.server_port}")
    finally:
        srv.shutdown()
    assert "SPIKE no update" in out, out


def test_unsigned_download_is_refused(need_bin):
    # the runtime-built updater still verifies the minisign signature of the download
    srv, reqs = make_server("dynamic")
    try:
        out = run_check(f"http://127.0.0.1:{srv.server_port}", mode="update-install")
    finally:
        srv.shutdown()
    assert "SPIKE install error" in out and "installed ok" not in out, out
    assert [r["path"] for r in reqs][1] == "/downloads/pkg"
    assert all(r["app"] == "0.0.0" for r in reqs), reqs  # builder headers also go on the download


def test_custom_target_selects_platform_entry(need_bin):
    srv, reqs = make_server("static")
    try:
        out = run_check(f"http://127.0.0.1:{srv.server_port}", target="linux-x86_64-deb")
    finally:
        srv.shutdown()
    assert "target=linux-x86_64-deb" in out and "app.deb" in out, out
    assert reqs[0]["path"].startswith("/api/app/update/linux-x86_64-deb/"), reqs
