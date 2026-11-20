"""WP-desktop L2: app self-update on real bundles (desktop-client "App self-update"; 12.35 E477, 12.73 X415).

Bundles at 0.9.0 and 0.9.1 signed with a throwaway updater key, plain http allowed (test builds only), under
`KC_UPDATE_BUNDLES` (default /tmp/kc-desktop-update): `mac/` from `client/scripts/update-bundles.sh <dir>/mac app`,
`linux/` from `client/scripts/linux-update-bundles.sh` (AppImage, .deb, built in the spike 2.15 image),
`win/` from `update-bundles.sh <dir>/win nsis` on Windows. A case skips when its bundles, OS or image are missing.

The module recreates keyconnect-api with `KEYCONNECT_VERSION=0.9.1` and copies the 0.9.1 update files into the
slot's `downloads` volume under the release names, so the real `/updates/latest.json` offers them. The installed
0.9.0 app runs `--update-check <server>`: the tray's update code once, one JSON line (`version`, `bundle`, `result`
none|notice|installed|failed, `detail`, `me` = status of one `/api/app/me` call when `KC_ACCESS_TOKEN` is set).
Linux cases run in Docker (`desktop_update_linux.sh`) as an unprivileged user; 127.0.0.1:<port> forwards to the
host so the manifest's `http://localhost` URLs work, and every request the app sends is logged.
"""

import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from kcstack import COMPOSE, PROXY, ROOT, wait_until
from test_release_downloads import BUSYBOX, volume
from test_websec_bff import admin, desktop_token, group, user  # noqa: F401 (fixtures)

NEW = "0.9.1"
BUNDLES = Path(os.environ.get("KC_UPDATE_BUNDLES", "/tmp/kc-desktop-update"))
MAC, LINUX, WIN = BUNDLES / "mac", BUNDLES / "linux", BUNDLES / "win"
PORT = urlsplit(PROXY).port or 80
LINUX_IMAGES = {"appimage": "kc-tauri-spike-linux", "deb": "kc-tauri-spike-linux"}


def _compose(*args: str, cmd: list[str] = COMPOSE) -> None:
    subprocess.run([*cmd, *args], check=True, cwd=ROOT, capture_output=True)


def _one(d: Path, pattern: str) -> Path | None:
    found = sorted(d.glob(pattern)) if d.is_dir() else []
    return found[0] if found else None


def _arch(name: str) -> str:
    return "arm64" if ("aarch64" in name or "arm64" in name) else "x64"


def update_files() -> dict[str, Path]:
    """Release name -> local 0.9.1 file, for every platform whose bundles were built."""
    files: dict[str, Path] = {}
    if tar := _one(MAC / NEW, "*.app.tar.gz"):  # built for this Mac's architecture
        files[f"KeyConnect-{NEW}-{_arch(platform.machine())}.app.tar.gz"] = tar
    if appimage := _one(LINUX / NEW, "*.AppImage"):
        files[f"KeyConnect-{NEW}-{_arch(appimage.name)}.AppImage"] = appimage
    if setup := _one(WIN / NEW, "*-setup.exe"):
        files[f"KeyConnect-Setup-{NEW}-{_arch(setup.name)}.exe"] = setup
    for name, path in list(files.items()):
        files[f"{name}.sig"] = path.with_name(path.name + ".sig")
    return files


def publish(files: dict[str, Path], truncate: str | None = None) -> None:
    """Replace the slot's 0.9.1 release directory with `files`; `truncate` names one served at half its size."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, path in files.items():
            data = path.read_bytes()
            (Path(tmp) / name).write_bytes(data[: len(data) // 2] if name == truncate else data)
        script = f"rm -rf /downloads/{NEW} && mkdir -p /downloads/{NEW} && cp /src/* /downloads/{NEW}/"
        mounts = ["-v", f"{volume()}:/downloads", "-v", f"{tmp}:/src:ro"]
        subprocess.run(["docker", "run", "--rm", *mounts, BUSYBOX, "sh", "-c", script], check=True, capture_output=True)


@pytest.fixture(scope="module")
def offered(stack, tmp_path_factory):
    """keyconnect-api at 0.9.1 with every built platform's update files; restored afterwards. Both recreations use a
    commit of the slot's running container: `keyconnect/api:dev` is shared by every slot and may hold another
    checkout's build, and the running image itself can be gone once that tag moved (containerd store)."""
    files = update_files()
    if not files:
        pytest.skip(f"no update bundles under {BUNDLES} (client/scripts/update-bundles.sh)")
    ps = subprocess.run([*COMPOSE, "ps", "-q", "keyconnect-api"], cwd=ROOT, capture_output=True, text=True, check=True)
    cid = ps.stdout.split()[0]
    image = f"keyconnect/api:update-test-{PORT}"
    subprocess.run(["docker", "commit", cid, image], capture_output=True, check=True)
    tmp = tmp_path_factory.mktemp("update")

    def up(env: str) -> None:
        extra = tmp / "api.yaml"
        extra.write_text(f"services:\n  keyconnect-api:\n    image: {image}\n{env}")
        cmd = [*COMPOSE[:-2], "-f", str(extra), *COMPOSE[-2:]]
        _compose("up", "-d", "--no-deps", "--no-build", "--wait", "keyconnect-api", cmd=cmd)

    up(f'    environment: {{ KEYCONNECT_VERSION: "{NEW}" }}\n')
    publish(files)
    assert wait_until(lambda: httpx.get(f"{PROXY}/updates/latest.json").status_code == 200, 60)
    yield files
    up("")


def check(binary: Path, token: str | None = None, timeout: float = 180) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "KC_ACCESS_TOKEN"}
    if token:
        env["KC_ACCESS_TOKEN"] = token
    p = subprocess.run(
        [str(binary), "--update-check", PROXY], env=env, capture_output=True, text=True, timeout=timeout, check=False
    )
    lines = [line for line in p.stdout.splitlines() if line.startswith("{")]
    assert lines, (p.returncode, p.stdout[-2000:], p.stderr[-2000:])
    return json.loads(lines[-1])


def linux(mode: str, token: str | None = None) -> dict:
    """Runs desktop_update_linux.sh; returns RESULT1/RESULT2 (dicts), SHA0/SHA1, REQ (paths), ERR (lines)."""
    image = LINUX_IMAGES[mode]
    if not _one(LINUX / "0.9.0", {"appimage": "*.AppImage", "deb": "*.deb"}[mode]):
        pytest.skip(f"no Linux {mode} bundle under {LINUX} (client/scripts/linux-update-bundles.sh)")
    if subprocess.run(["docker", "image", "inspect", image], capture_output=True, check=False).returncode:
        pytest.skip(f"docker image {image} missing (tests/spikes/tauri/linux)")
    args = ["docker", "run", "--rm", "-e", f"PORT={PORT}", "-v", f"{LINUX}:/bundles:ro"]
    args += ["-v", f"{Path(__file__).parent / 'desktop_update_linux.sh'}:/probe.sh:ro"]
    if token:
        args += ["-e", f"KC_ACCESS_TOKEN={token}"]
    args += [image, "bash", "/probe.sh", mode]
    p = subprocess.run(args, check=False, capture_output=True, text=True, timeout=600)
    out: dict = {"REQ": [], "ERR": [], "raw": p.stdout + p.stderr}
    for line in p.stdout.splitlines():
        key, _, rest = line.partition(" ")
        if key in ("REQ", "ERR"):
            out[key].append(rest)
        elif key.startswith("RESULT"):
            out[key] = json.loads(rest) if rest.startswith("{") else {"raw": rest}
        elif key.startswith("SHA"):
            out[key] = rest
    return out


def _installed_mac(tmp_path: Path) -> Path:
    if sys.platform != "darwin":
        pytest.skip("macOS .app case runs on macOS")
    app = _one(MAC / "0.9.0", "*.app")
    if not app:
        pytest.skip(f"no macOS bundle under {MAC} (client/scripts/update-bundles.sh)")
    dest = tmp_path / "Applications" / app.name
    shutil.copytree(app, dest, symlinks=True)
    return dest


def _plist_version(app: Path) -> str:
    return plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"]


def _mac_bin(app: Path) -> Path:
    return app / "Contents/MacOS/keyconnect-desktop"


# ---------- 12.35 (E477): .app, NSIS, AppImage install 0.9.1; .deb only tells ----------


def test_macos_app_installs_update(offered, tmp_path):
    """E477 (12.35), macOS .app at 0.9.0, server offers 0.9.1: the updater installs 0.9.1."""
    app = _installed_mac(tmp_path)
    first = check(_mac_bin(app))
    assert first["version"] == "0.9.0" and first["bundle"] == "app", first
    assert first["result"] == "installed" and first["detail"] == NEW, first
    assert _plist_version(app) == NEW
    again = check(_mac_bin(app))
    assert again["version"] == NEW and again["result"] == "none", again


def test_appimage_installs_update(offered):
    """E477 (12.35), AppImage at 0.9.0: the updater replaces the AppImage with 0.9.1."""
    out = linux("appimage")
    first, again = out.get("RESULT1", {}), out.get("RESULT2", {})
    assert first.get("version") == "0.9.0" and first.get("bundle") == "appimage", out["raw"][-3000:]
    assert first.get("result") == "installed" and first.get("detail") == NEW, out["raw"][-3000:]
    assert again.get("version") == NEW and again.get("result") == "none", out["raw"][-3000:]
    assert out["SHA0"] != out["SHA1"]
    assert any(p.startswith(f"/updates/{NEW}/") and p.endswith(".AppImage") for p in out["REQ"]), out["REQ"]


@pytest.mark.parametrize("mode", ["deb"])
def test_deb_shows_notice_and_downloads_nothing(offered, mode):
    """E477 (12.35), .deb at 0.9.0: "Update available, download from the Desktop app page", 0 update files."""
    out = linux(mode)
    for key in ("RESULT1", "RESULT2"):
        r = out.get(key, {})
        assert r.get("version") == "0.9.0" and r.get("bundle") == mode, out["raw"][-3000:]
        assert r.get("result") == "notice", out["raw"][-3000:]
        assert r.get("detail") == "Update available, download from the Desktop app page"
    assert out["SHA0"] == out["SHA1"]
    assert "/updates/latest.json" in out["REQ"], out["REQ"]
    assert not [p for p in out["REQ"] if p.startswith(f"/updates/{NEW}/")], out["REQ"]


def test_windows_nsis_installs_update(offered):
    """E477 (12.35), Windows NSIS install at 0.9.0: the updater installs 0.9.1 (runs on a Windows runner only)."""
    if sys.platform != "win32":
        pytest.skip("Windows NSIS case runs on Windows")
    setup = _one(WIN / "0.9.0", "*-setup.exe")
    if not setup:
        pytest.skip(f"no Windows bundle under {WIN}")
    subprocess.run([str(setup), "/S"], check=True)
    roots = [Path(os.environ.get(v, "")) for v in ("ProgramFiles", "LOCALAPPDATA")]
    exe = next(p for r in roots for p in r.glob("**/KeyConnect/keyconnect-desktop.exe"))
    subprocess.run([str(exe), "--update-check", PROXY], timeout=180, check=False)  # exits into the NSIS installer
    assert wait_until(lambda: check(exe)["version"] == NEW, 180, 5)
    assert check(exe)["result"] == "none"


# ---------- 12.73 (X415): truncated download ----------


@pytest.fixture
def truncated(offered):
    def serve(name_suffix: str) -> None:
        name = next(n for n in offered if n.endswith(name_suffix))
        publish(offered, truncate=name)

    yield serve
    publish(offered)


def test_truncated_appimage_installs_nothing(offered, truncated, user):  # noqa: F811
    """X415 (12.73): AppImage 0.9.1 download truncated at 50%: signature check fails, nothing installed, the app
    stays on 0.9.0 and its next `/api/app/*` call succeeds."""
    truncated(".AppImage")
    out = linux("appimage", token=desktop_token(user))
    first, again = out.get("RESULT1", {}), out.get("RESULT2", {})
    assert first.get("version") == "0.9.0" and first.get("result") == "failed", out["raw"][-3000:]
    assert "signature" in first.get("detail", "").lower(), first
    assert first.get("me") == 200, first
    assert again.get("version") == "0.9.0" and again.get("me") == 200, again
    assert out["SHA0"] == out["SHA1"]


def test_truncated_app_tar_installs_nothing(offered, truncated, user, tmp_path):  # noqa: F811
    """X415 (12.73), same rule on the macOS update file: nothing installed, still 0.9.0, `/api/app/me` 200."""
    app = _installed_mac(tmp_path)
    truncated(".app.tar.gz")
    before = _plist_version(app)
    first = check(_mac_bin(app), token=desktop_token(user))
    assert first["version"] == "0.9.0" and first["result"] == "failed", first
    assert "signature" in first["detail"].lower(), first
    assert first["me"] == 200, first
    assert before == _plist_version(app) == "0.9.0"
