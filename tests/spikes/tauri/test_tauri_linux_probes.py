"""Spike 2.15: Linux tray clicks, notification actions and .deb/.rpm updates of the pinned Tauri crates.

Runs the probe scripts in tests/spikes/tauri/linux inside Docker. Prepare once (see the report
docs/research/spikes/2.15-tauri-platform-limits.md):
  docker build -t kc-tauri-spike-linux tests/spikes/tauri/linux
  docker build -t kc-tauri-spike-fedora tests/spikes/tauri/linux/fedora
  # binaries /target/spike-{appindicator,ksni} + signed bundles /target/rel in volume kc-tauri-target
Skips when Docker, the images or the volume are absent.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.spike

HERE = Path(__file__).parent


def _docker_ok(*images: str) -> bool:
    if not shutil.which("docker"):
        return False
    for img in images:
        if subprocess.run(check=False, args=["docker", "image", "inspect", img], capture_output=True).returncode:
            return False
    return not subprocess.run(
        check=False, args=["docker", "volume", "inspect", "kc-tauri-target"], capture_output=True
    ).returncode


def probe(script: str, image: str = "kc-tauri-spike-linux", env: dict[str, str] | None = None) -> str:
    if not _docker_ok(image):
        pytest.skip(f"docker image {image} or volume kc-tauri-target missing")
    args = ["docker", "run", "--rm", "-v", f"{HERE / 'linux'}:/probe:ro", "-v", "kc-tauri-target:/target"]
    for k, v in (env or {}).items():
        args += ["-e", f"{k}={v}"]
    proc = subprocess.run(
        check=False, args=[*args, image, "bash", f"/probe/{script}"], capture_output=True, text=True, timeout=600
    )
    return proc.stdout + proc.stderr


def _section(out: str, name: str) -> str:
    return out.split(f"=== {name}", 1)[1].split("===", 1)[0]


def test_tray_clicks_per_linux_backend():
    out = probe("probe_tray.sh", env={"KC_WATCHER": "1"})
    appind, ksni = _section(out, "spike-appindicator"), _section(out, "spike-ksni")
    # Tauri default backend (libappindicator): no Activate method, no click event, menu works
    assert "No such method" in appind and "tray click" not in appind, appind
    assert "SPIKE menu event id=open" in appind, appind
    # KSNI backend: left + middle click arrive, menu works
    assert "SPIKE tray click button=Left state=Up" in ksni, ksni
    assert "SPIKE tray click button=Middle state=Up" in ksni, ksni
    assert "SPIKE menu event id=open" in ksni, ksni


def test_ksni_without_watcher_fails_setup():
    out = probe("probe_tray.sh")
    assert "failed to register to the StatusNotifierWatcher" in _section(out, "spike-ksni"), out


def test_notification_action_buttons_linux():
    out = probe("probe_notify.sh")
    assert "SPIKE notification action id=yes" in out, out
    assert "SPIKE notification action id=no" in out, out
    assert "SPIKE notification action id=tap" in out, out


def test_deb_update_needs_root():
    out = probe("probe_deb.sh")
    a, b = _section(out, "A: deb"), _section(out, "B: deb")
    assert "install error" in a and "version now: 0.0.0" in a, a
    assert "installed ok" in b and "version now: 0.1.0" in b, b


def test_rpm_update_needs_root():
    out = probe("probe_rpm.sh", image="kc-tauri-spike-fedora")
    a, b = _section(out, "A: rpm"), _section(out, "B: rpm")
    assert "install error" in a and "kc-spike-0.0.0" in a, a
    assert "installed ok" in b and "kc-spike-0.1.0" in b, b
    assert "bundle=rpm" in out, out
