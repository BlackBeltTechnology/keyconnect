"""WP-web: a release installer set on the running stack (E418, E419). Writes 0.8.0 and 0.9.0 into the slot's
`downloads` volume (10 installers each with distinct sizes, real detached GPG signatures for .deb and AppImage,
`SHA256SUMS`, the public key and its fingerprint, Tauri update files) and recreates keyconnect-api on
`KEYCONNECT_VERSION=0.9.0` with a download URL secret. `down` recreates it on the default version.
CLI for the L3 global setup: `python tests/integration/web_release.py up|down` (slot env from ops/test-stack.sh).
"""

import hashlib
import io
import secrets
import subprocess
import sys
import tarfile
import tempfile

from kcstack import COMPOSE, ROOT, with_env

VERSION, OLD = "0.9.0", "0.8.0"
# Release names (release-deployment "Installers per platform"); `{v}` = version.
INSTALLERS = [
    "KeyConnect-{v}-arm64.dmg",
    "KeyConnect-{v}-x64.dmg",
    "KeyConnect-Setup-{v}-x64.exe",
    "KeyConnect-Setup-{v}-arm64.exe",
    "KeyConnect-{v}-x64-portable.zip",
    "KeyConnect-{v}-arm64-portable.zip",
    "KeyConnect-{v}-x64.AppImage",
    "KeyConnect-{v}-arm64.AppImage",
    "keyconnect_{v}_amd64.deb",
    "keyconnect_{v}_arm64.deb",
]
UPDATES = (
    "KeyConnect-{v}-arm64.app.tar.gz",
    "KeyConnect-{v}-x64.app.tar.gz",
    "KeyConnect-Setup-{v}-x64.exe",
    "KeyConnect-Setup-{v}-arm64.exe",
    "KeyConnect-{v}-x64.AppImage",
    "KeyConnect-{v}-arm64.AppImage",
)


def names(version: str) -> list[str]:
    return [n.format(v=version) for n in INSTALLERS]


def size(version: str, i: int) -> int:
    return 1000 + 37 * i + (5 if version == OLD else 0)


def _compose() -> list[str]:
    """The stack's compose files, with the accounts overlay when it runs (keeps LITELLM_URL on the fault proxy)."""
    overlay = [*COMPOSE[:-2], "-f", str(ROOT / "tests/integration/accounts_compose.yaml"), *COMPOSE[-2:]]
    p = subprocess.run([*overlay, "ps", "-q", "litellm-fault"], check=False, cwd=ROOT, capture_output=True, text=True)
    return overlay if p.returncode == 0 and p.stdout.strip() else COMPOSE


def _gpg(home: str, *args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(
        ["gpg", "--homedir", home, "--batch", "--yes", *args], input=data, capture_output=True, check=True
    ).stdout


def _release_tar() -> bytes:
    with tempfile.TemporaryDirectory() as home:
        _gpg(home, "--passphrase", "", "--quick-gen-key", "KeyConnect Release <release@test.invalid>", "ed25519")
        cols = _gpg(home, "--with-colons", "--fingerprint").decode().splitlines()
        fingerprint = next(line.split(":")[9] for line in cols if line.startswith("fpr:"))
        pub = _gpg(home, "--armor", "--export")
        files: dict[str, bytes] = {}
        for v in (OLD, VERSION):
            sums = []
            for i, name in enumerate(names(v)):
                body = bytes([i]) * size(v, i)
                files[f"{v}/{name}"] = body
                sums.append(f"{hashlib.sha256(body).hexdigest()}  {name}")
                if name.endswith((".deb", ".AppImage")):
                    files[f"{v}/{name}.asc"] = _gpg(home, "--armor", "--detach-sign", "-o", "-", data=body)
            for update in UPDATES:
                name = update.format(v=v)
                files.setdefault(f"{v}/{name}", b"update")  # Setup.exe/.AppImage are the installers
                files[f"{v}/{name}.sig"] = b"minisign-signature"
            files[f"{v}/SHA256SUMS"] = ("\n".join(sums) + "\n").encode()
            files[f"{v}/keyconnect-gpg.asc"] = pub
            files[f"{v}/gpg-fingerprint.txt"] = fingerprint.encode()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for path, body in files.items():
            info = tarfile.TarInfo(path)
            info.size, info.mode = len(body), 0o644
            tar.addfile(info, io.BytesIO(body))
    return out.getvalue()


RECREATE = ("up", "-d", "--no-deps", "--force-recreate", "--wait")


def _api(env: dict[str, str]) -> None:
    subprocess.run(
        [*with_env(_compose(), "keyconnect-api", env), *RECREATE, "keyconnect-api"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )


def up() -> None:
    script = f"rm -rf /downloads/{OLD} /downloads/{VERSION} && tar -x -C /downloads"
    subprocess.run(
        [*COMPOSE, "run", "--rm", "--no-deps", "-T", "installers-init", "sh", "-c", script],
        cwd=ROOT,
        check=True,
        capture_output=True,
        input=_release_tar(),
    )
    _api({"KEYCONNECT_VERSION": VERSION, "KEYCONNECT_DOWNLOAD_URL_SECRET": secrets.token_urlsafe(32)})


def down() -> None:
    _api({"KEYCONNECT_VERSION": "dev", "KEYCONNECT_DOWNLOAD_URL_SECRET": ""})


if __name__ == "__main__":
    {"up": up, "down": down}[sys.argv[1]]()
