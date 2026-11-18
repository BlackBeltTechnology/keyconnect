"""Checks a release file set before anything is published (release-deployment "Versioned release from CI",
"Installers per platform", "Signed installers"): exactly the 9 installers and 5 update files of the tag's version,
a Tauri `.sig` per update file, a detached `.asc` per .deb and AppImage, SHA256SUMS covering every installer and
update file with matching hashes, the GPG public key, and no update manifest (keyconnect-api builds it).
Usage: check_release_set.py <dir> <version>"""

import hashlib
import sys
from pathlib import Path


def expected(v: str) -> tuple[set[str], set[str], set[str]]:
    p = f"KeyConnect_{v}_"
    installers = {f"{p}universal.dmg", f"{p}x64.msi", f"{p}arm64.msi"}
    installers |= {f"{p}{a}.{f}" for a in ("x64", "arm64") for f in ("AppImage", "deb", "rpm")}
    updates = {f"{p}universal.app.tar.gz", f"{p}x64.msi", f"{p}arm64.msi", f"{p}x64.AppImage", f"{p}arm64.AppImage"}
    detached = {f"{p}{a}.{f}.asc" for a in ("x64", "arm64") for f in ("AppImage", "deb")}
    return installers, updates, detached


def problems(d: Path, v: str) -> list[str]:
    installers, updates, detached = expected(v)
    want = installers | updates | {f"{u}.sig" for u in updates} | detached
    want |= {"SHA256SUMS", "keyconnect-gpg.asc", "gpg-fingerprint.txt"}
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
    found = problems(Path(sys.argv[1]), sys.argv[2])
    print("\n".join(found) or f"release set {sys.argv[2]}: complete")
    sys.exit(1 if found else 0)
