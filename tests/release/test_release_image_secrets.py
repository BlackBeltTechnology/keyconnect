"""X438 (13.46) secrets outside images: `.github/scripts/image_secret_scan.py` finds seeded canaries in any layer
(also one deleted by a later layer), in the image environment and private key blocks, and nothing in a clean
image; CI seeds the `.env` before building and scans before any push."""

import base64
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCAN = ROOT / ".github/scripts/image_secret_scan.py"
BASE = "busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
docker = pytest.mark.skipif(not shutil.which("docker"), reason="docker CLI not found")


def load(path: str) -> dict:
    return yaml.safe_load((ROOT / path).read_text())


@pytest.fixture
def image():
    tags: list[str] = []

    def build(dockerfile: str, files: dict[str, str], tmp: Path) -> str:
        tag = f"kc-secret-scan-test:{uuid.uuid4().hex[:8]}"
        for name, text in files.items():
            (tmp / name).write_text(text)
        (tmp / "Dockerfile").write_text(f"FROM {BASE}\n{dockerfile}")
        subprocess.run(["docker", "build", "-q", "-t", tag, str(tmp)], check=True, capture_output=True)
        tags.append(tag)
        return tag

    yield build
    for t in tags:
        subprocess.run(["docker", "rmi", "-f", t], capture_output=True, check=False)


def scan(env: Path, tag: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCAN), "--env", str(env), tag], capture_output=True, text=True, check=False, timeout=300
    )


def canary_env(tmp: Path) -> tuple[Path, str]:
    value = f"kc-canary-{uuid.uuid4().hex}"
    env = tmp / "canary.env"
    env.write_text(f"KEYCONNECT_DOMAIN=localhost\nKC_SECRET_CANARY={value}\nPG_PASSWORD_ROOT=short\n")
    return env, value


@docker
def test_canary_in_deleted_layer_and_env_found_clean_image_passes(image, tmp_path):
    env, value = canary_env(tmp_path)
    leaked = image(
        f"COPY leak.txt /etc/leak.txt\nRUN rm /etc/leak.txt\nENV LEAK={value}\n", {"leak.txt": value}, tmp_path
    )
    r = scan(env, leaked)
    assert r.returncode == 1, r.stdout + r.stderr
    hits = [x for x in r.stdout.splitlines() if x.endswith("value of KC_SECRET_CANARY")]
    assert any(x.endswith("/etc/leak.txt: value of KC_SECRET_CANARY") for x in hits), r.stdout
    assert len(hits) >= 2  # the layer file and the image config (environment)
    assert value not in r.stdout + r.stderr
    clean = image("ENV MODE=prod\n", {}, tmp_path)
    r = scan(env, clean)
    assert r.returncode == 0 and "0 findings" in r.stdout, r.stdout + r.stderr


@docker
def test_private_key_block_found_header_alone_not(image, tmp_path):
    env, value = canary_env(tmp_path)
    kind = "PRIVATE" + " KEY"  # never a key block in the repository itself
    body = base64.encodebytes(os.urandom(400)).decode()
    key = f"-----BEGIN {kind}-----\n{body}-----END {kind}-----\n"
    parser = f'HEADER = "-----BEGIN {kind}-----"\n'
    r = scan(env, image("COPY k.pem /k.pem\n", {"k.pem": key}, tmp_path))
    assert r.returncode == 1 and "/k.pem: private key block" in r.stdout, r.stdout + r.stderr
    r = scan(env, image("COPY parse.py /parse.py\n", {"parse.py": parser}, tmp_path))
    assert r.returncode == 0, r.stdout
    # a third-party package's public test fixture: the key block is not reported, a seeded value still is
    tests = "/usr/lib/python3/site-packages/pkg/test/"
    r = scan(env, image(f"COPY k.pem {tests}k.pem\n", {"k.pem": key}, tmp_path))
    assert r.returncode == 0, r.stdout
    r = scan(env, image(f"COPY k.pem {tests}k.pem\n", {"k.pem": key + value}, tmp_path))
    assert r.returncode == 1 and "k.pem: value of KC_SECRET_CANARY" in r.stdout, r.stdout


def test_release_seeds_env_and_scans_before_push():
    steps = load(".github/workflows/release.yml")["jobs"]["images"]["steps"]
    text = [yaml.safe_dump(s) for s in steps]
    seed = next(i for i, t in enumerate(text) if "ops/dev-env.sh" in t and "KC_SECRET_CANARY" in t)
    check = next(i for i, s in enumerate(steps) if s.get("with", {}).get("load") is True)
    scan_i = next(i for i, t in enumerate(text) if "image_secret_scan.py" in t)
    push = next(i for i, s in enumerate(steps) if s.get("with", {}).get("push") is True)
    assert seed < check < scan_i < push
    assert "local/keyconnect-${{ matrix.name }}:check" in text[scan_i]


def test_release_integration_scans_the_built_images():
    steps = load(".github/workflows/release.yml")["jobs"]["integration"]["steps"]
    text = [yaml.safe_dump(s) for s in steps]
    seed = next(i for i, t in enumerate(text) if "ops/dev-env.sh" in t and "KC_SECRET_CANARY" in t)
    up = next(i for i, t in enumerate(text) if "--build" in t)
    scan_i = next(i for i, t in enumerate(text) if "image_secret_scan.py" in t)
    assert seed < up < scan_i
    for name in ("api", "litellm", "keycloak", "backup"):
        assert f"keyconnect/{name}:s0" in text[scan_i]  # ops/test-stack.sh 0 tags them sN
