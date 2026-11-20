"""Secrets outside images (release-deployment, X438): scans every layer, the config (environment, history) and the
manifest of each image for the secret values of `.env` files (the CI's generated secrets plus seeded canaries, the
backup age identity) and for private key blocks. Exit 1 and one line per finding (never the value):
  image_secret_scan.py --env ops/.env [--env ops/.backup-identity.txt] IMAGE...
`docker save` is streamed and read in memory: nothing is written to disk."""

import argparse
import io
import re
import subprocess
import sys
import tarfile

SECRET_NAME = re.compile(r"SECRET|PASSWORD|_KEY$|TOKEN|CANARY")
# (prefix found with bytes.find, then the full pattern) -> label
PATTERNS = {
    b"PRIVATE KEY": (
        rb"-----BEGIN ([A-Z ]*)PRIVATE KEY( BLOCK|)-----\r?\n(?:[A-Za-z0-9+/=:, -]*\r?\n)*?[A-Za-z0-9+/=\r\n]{200,}"
        rb"-----END \1PRIVATE KEY\2-----",
        "private key block",
    ),
}
PATTERN_LABELS = [label for _, label in PATTERNS.values()]
# only the generic patterns are skipped there; the seeded secret values are searched in every file
THIRD_PARTY_TEST = re.compile(r"/site-packages/[^/]+/(?:.+/)?tests?/")
CHUNK = 1 << 20
SMALL = 4 << 20


def secrets(files: list[str]) -> dict[str, bytes]:
    """Secret values by name: `.env` lines whose name looks secret, and age identities (`AGE-SECRET-KEY-...`)."""
    out = {}
    for path in files:
        for i, line in enumerate(open(path).read().splitlines()):
            name, sep, value = line.partition("=")
            if line.startswith("AGE-SECRET-KEY-"):
                out[f"{path}:{i + 1}"] = line.encode()
            elif sep and SECRET_NAME.search(name) and len(value) >= 12:
                out[name] = value.encode()
    return out


def scanner(found: dict[str, bytes]):
    literals = [(v, f"value of {n}") for n, v in found.items()]
    patterns = [(k, re.compile(rx), label) for k, (rx, label) in PATTERNS.items()]
    keep = max([len(v) for v in found.values()] + [128])

    def scan(f) -> set[str]:
        hits, tail = set(), b""
        while chunk := f.read(CHUNK):
            buf = tail + chunk
            hits |= {label for v, label in literals if v in buf}
            hits |= {label for k, rx, label in patterns if k in buf and rx.search(buf)}
            tail = buf[-keep:]
        return hits

    return scan


def scan_layer(tar: tarfile.TarFile, where: str, scan, findings: list[str]) -> None:
    for m in tar:
        if m.isfile() and (f := tar.extractfile(m)):
            hits = scan(f)
            if THIRD_PARTY_TEST.search(m.name):
                hits -= set(PATTERN_LABELS)  # public test fixtures of a package (e.g. tornado/test/test.key)
            findings += [f"{where}:/{m.name}: {h}" for h in sorted(hits)]


def scan_image(image: str, scan) -> list[str]:
    findings: list[str] = []
    save = subprocess.Popen(["docker", "save", image], stdout=subprocess.PIPE)
    with tarfile.open(fileobj=save.stdout, mode="r|") as outer:
        for m in outer:
            if not m.isfile():
                continue
            f = outer.extractfile(m)
            where = f"{image} {m.name}"
            if m.size <= SMALL:
                data = f.read()
                try:  # a small layer (OCI blobs are uncompressed tars too): its files, not the raw tar bytes
                    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as inner:
                        scan_layer(inner, where, scan, findings)
                except tarfile.ReadError:
                    findings += [f"{where}: {h}" for h in sorted(scan(io.BytesIO(data)))]
            else:
                with tarfile.open(fileobj=f, mode="r|*") as inner:
                    scan_layer(inner, where, scan, findings)
    if save.wait() != 0:
        findings.append(f"{image}: docker save failed")
    return findings


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True, action="append", help=".env or age identity file (repeatable)")
    ap.add_argument("images", nargs="+")
    a = ap.parse_args()
    found = secrets(a.env)
    if not found:
        print(f"image-secret-scan: no secret values in {a.env}", file=sys.stderr)
        return 2
    scan = scanner(found)
    findings = [x for image in a.images for x in scan_image(image, scan)]
    for x in findings:
        print(x)
    print(f"image-secret-scan: {len(findings)} findings in {len(a.images)} images ({len(found)} values)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
