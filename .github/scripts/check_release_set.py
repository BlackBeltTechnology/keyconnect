"""Checks a release file set before anything is published (release-deployment "Versioned release from CI",
"Installers per platform", "Signed installers"): exactly the 10 installers and 6 update files of the tag's version
under the release names, a Tauri `.sig` per update file, a detached `.asc` per .deb and AppImage with the GPG public
key and fingerprint (none of the three with `--no-gpg`: no GPG key configured, Linux packages unsigned),
SHA256SUMS covering every installer and update file with matching hashes, and no update manifest (keyconnect-api
builds it). Usage: check_release_set.py <dir> <version> [--no-gpg]"""

import hashlib
import sys
from pathlib import Path

ARCHES = ("x64", "arm64")
DEB_ARCH = {"x64": "amd64", "arm64": "arm64"}


def expected(v: str) -> tuple[set[str], set[str], set[str]]:
    installers = {f"KeyConnect-{v}-{a}.dmg" for a in ARCHES}
    installers |= {f"KeyConnect-Setup-{v}-{a}.exe" for a in ARCHES}
    installers |= {f"KeyConnect-{v}-{a}-portable.zip" for a in ARCHES}
    installers |= {f"KeyConnect-{v}-{a}.AppImage" for a in ARCHES}
    debs = {f"keyconnect_{v}_{DEB_ARCH[a]}.deb" for a in ARCHES}
    installers |= debs
    updates = {f"KeyConnect-{v}-{a}.app.tar.gz" for a in ARCHES}
    updates |= {f"KeyConnect-Setup-{v}-{a}.exe" for a in ARCHES}
    updates |= {f"KeyConnect-{v}-{a}.AppImage" for a in ARCHES}
    detached = {f"{n}.asc" for n in debs | {f"KeyConnect-{v}-{a}.AppImage" for a in ARCHES}}
    return installers, updates, detached


def problems(d: Path, v: str, gpg: bool = True) -> list[str]:
    installers, updates, detached = expected(v)
    want = installers | updates | {f"{u}.sig" for u in updates} | {"SHA256SUMS"}
    if gpg:
        want |= detached | {"keyconnect-gpg.asc", "gpg-fingerprint.txt"}
    have = {f.name for f in d.iterdir() if f.is_file()}
    out = [f"missing: {n}" for n in sorted(want - have)] + [f"unexpected: {n}" for n in sorted(have - want)]
    sums: dict[str, str] = {}
    if (d / "SHA256SUMS").is_file():
        for line in (d / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split(maxsplit=1)
            sums[name.lstrip("*")] = digest
    for n in sorted(installers | updates):
        if n not in sums:
            out.append(f"not in SHA256SUMS: {n}")
        elif (d / n).is_file() and hashlib.sha256((d / n).read_bytes()).hexdigest() != sums[n]:
            out.append(f"SHA256SUMS mismatch: {n}")
    return out


if __name__ == "__main__":
    gpg = "--no-gpg" not in sys.argv[3:]
    found = problems(Path(sys.argv[1]), sys.argv[2], gpg)
    print("\n".join(found) or f"release set {sys.argv[2]}: complete{'' if gpg else ' (no GPG signatures)'}")
    sys.exit(1 if found else 0)
