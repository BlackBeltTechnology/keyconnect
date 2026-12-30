"""CI supply-chain gates of the release workflow: enterprise import scan (3.9) and the LiteLLM file hash check
(3.10, 13.31). The hash test builds fixture images; it runs when the official and dev litellm images are present
locally (CI: after the image build step), else it is skipped."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / ".github/scripts"
OFFICIAL = re.search(r"ARG LITELLM_IMAGE=(\S+)", (ROOT / "ops/litellm/Dockerfile").read_text())[1]  # type: ignore[index]
BUILT = f"keyconnect/litellm:{os.environ.get('KC_IMAGE_TAG', 'dev')}"


def scan(path: Path) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPTS / "enterprise_scan.py"), str(path)]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def test_enterprise_scan_finds_lazy_import(tmp_path):
    (tmp_path / "ok.py").write_text("import litellm\nfrom litellm.integrations.custom_logger import CustomLogger\n")
    (tmp_path / "bad.py").write_text("def f():\n    x = 1\n    import litellm_enterprise.proxy\n    return x\n")
    r = scan(tmp_path)
    assert r.returncode == 1 and f"{tmp_path / 'bad.py'}:3: imports litellm_enterprise.proxy" in r.stdout
    assert "ok.py" not in r.stdout


def test_enterprise_scan_finds_import_module(tmp_path):
    src = "import importlib\n\n\ndef g():\n    importlib.import_module('litellm_enterprise')\n"
    (tmp_path / "dyn.py").write_text(src)
    r = scan(tmp_path)
    assert r.returncode == 1 and "dyn.py:5" in r.stdout


def test_real_plugin_is_clean():
    assert scan(ROOT / "server/plugin/src").returncode == 0


def _have(image: str) -> bool:
    return subprocess.run(["docker", "image", "inspect", image], capture_output=True, check=False).returncode == 0


@pytest.mark.skipif(not (_have(OFFICIAL) and _have(BUILT)), reason="litellm images not built locally")
def test_hash_check_names_overwritten_dependency_file(tmp_path):
    (tmp_path / "Dockerfile").write_text(
        f"FROM {BUILT}\nRUN echo tampered >> /app/.venv/lib/python3.13/site-packages/certifi/cacert.pem\n"
    )
    tag = "keyconnect/litellm:hash-check-fixture"
    subprocess.run(["docker", "build", "-q", "-t", tag, str(tmp_path)], check=True, capture_output=True)
    try:
        r = subprocess.run(
            [str(SCRIPTS / "litellm-hash-check.sh"), OFFICIAL, tag], capture_output=True, text=True, check=False
        )
        assert r.returncode == 1 and "changed: certifi/cacert.pem" in r.stdout
        ok = subprocess.run([str(SCRIPTS / "litellm-hash-check.sh"), OFFICIAL, BUILT], capture_output=True, check=False)
        assert ok.returncode == 0  # the real plugin installed with --no-deps passes
    finally:
        subprocess.run(["docker", "rmi", "-f", tag], capture_output=True, check=False)


# ---- orjson -> meteorjson (orjson 3.13.0 has no fixed release; LiteLLM 1.109.1 imports it)

REQUIREMENTS = ROOT / "ops/litellm/meteorjson.txt"


def test_no_orjson_in_the_lock_and_the_image_installs_the_locked_wheels():
    lock = (ROOT / "uv.lock").read_text()
    assert 'name = "orjson"' not in lock
    pins = dict(re.findall(r"^([a-z-]+)==(\S+)", REQUIREMENTS.read_text(), re.M))
    assert set(pins) == {"meteorjson", "meteorjson-orjson"}
    for name, version in pins.items():
        assert f'name = "{name}"\nversion = "{version}"\n' in lock, name
    hashes = re.findall(r"--hash=(sha256:[0-9a-f]{64})", REQUIREMENTS.read_text())
    assert len(hashes) == 3 and all(f'hash = "{h}"' in lock for h in hashes)  # amd64, arm64, the compat wheel


def _triggers(image: str) -> list[str]:
    cmd = ["docker", "run", "--rm", "--network", "none", "-e", "PYTHONMALLOC=debug"]
    cmd += ["-v", f"{ROOT / 'tests/release/orjson_triggers.py'}:/triggers.py:ro", "--entrypoint", "python", image]
    r = subprocess.run([*cmd, "/triggers.py"], capture_output=True, text=True, check=True, timeout=600)
    return r.stdout.splitlines()


@pytest.mark.skipif(not (_have(OFFICIAL) and _have(BUILT)), reason="litellm images not built locally")
def test_built_image_runs_meteorjson_for_import_orjson_and_the_advisories_do_not_reproduce():
    code = "import orjson, meteorjson, importlib.metadata as m; assert orjson is meteorjson; "
    code += "assert not [d for d in m.distributions() if d.metadata['Name'] == 'orjson']; print(orjson.__file__)"
    run = ["docker", "run", "--rm", "--network", "none", "--entrypoint", "python", BUILT, "-c", code]
    r = subprocess.run(run, capture_output=True, text=True, check=False)
    assert r.returncode == 0 and "/meteorjson/" in r.stdout, r.stdout + r.stderr
    # the triggers are real: each one reproduces on the official image's orjson, none on ours
    assert [line.split()[1] for line in _triggers(OFFICIAL)] == ["reproduces"] * 3
    assert [line.split()[1] for line in _triggers(BUILT)] == ["clean"] * 3
