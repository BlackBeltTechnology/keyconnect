"""L2 (gateway-runtime "Model map base extracted from the pinned image": 3.41 / E145): `model-map-init` writes the
pinned LiteLLM image's bundled map under a path keyed by the image digest. Upgrade D1 -> D2 and rollback -> D1 on a
throwaway volume, with the slot's real LiteLLM image: D1 is the image as built (its baked `KC_LITELLM_IMAGE`),
D2 the same image with another pinned digest and another bundled map (bind-mounted over the bundled file).
"""

import json
import os
import subprocess
import uuid

import pytest

TAG = os.environ.get("KC_IMAGE_TAG", "dev")
IMAGE = f"keyconnect/litellm:{TAG}"
PY = "/app/.venv/bin/python"
BUNDLED = "/app/.venv/lib/python3.13/site-packages/litellm/model_prices_and_context_window_backup.json"


def docker(*args: str, input: str | None = None) -> str:
    p = subprocess.run(["docker", *args], capture_output=True, text=True, input=input, check=False, timeout=180)
    assert p.returncode == 0, p.stderr[-2000:]
    return p.stdout


@pytest.fixture
def volume():
    name = f"kc-{TAG}-mapbase-{uuid.uuid4().hex[:8]}"
    docker("volume", "create", name)
    yield name
    subprocess.run(["docker", "volume", "rm", "-f", name], capture_output=True, check=False)


def test_e145_base_map_keyed_by_digest_and_rollback_restores_d1(stack, volume, tmp_path):
    image = IMAGE
    d1 = docker("run", "--rm", "--entrypoint", "sh", image, "-c", "echo $KC_LITELLM_IMAGE").strip()
    assert "@sha256:" in d1, d1
    bundled = docker("run", "--rm", "--entrypoint", "cat", image, BUNDLED)
    d1_sha = docker("run", "--rm", "--entrypoint", "sha256sum", image, BUNDLED).split()[0]
    d2_map = json.loads(bundled) | {"kc-probe-new-model": {"litellm_provider": "openai", "mode": "chat"}}
    (tmp_path / "d2.json").write_text(json.dumps(d2_map))
    (tmp_path / "d2.json").chmod(0o644)
    d2 = d1.split("@")[0] + "@sha256:" + "d2" * 32

    def start(ref: str, *mount: str) -> None:  # model-map-init on stack start
        docker("run", "--rm", "--user", "0:0", "-e", f"KC_LITELLM_IMAGE={ref}", "-v", f"{volume}:/mm", *mount,
               "--entrypoint", PY, image, "-m", "keyconnect_plugin.servedmap", "/mm")  # fmt: skip

    start(d1)
    start(d2, "-v", f"{tmp_path / 'd2.json'}:{BUNDLED}:ro")  # upgrade
    start(d1)  # rollback
    listing = (
        "import hashlib,json,pathlib;p=pathlib.Path('/mm');"
        "print(json.dumps({'dirs':{d.name:hashlib.sha256((d/'base.json').read_bytes()).hexdigest()"
        " for d in p.iterdir() if d.is_dir()},'current':json.loads((p/'current.json').read_text())}))"
    )
    got = json.loads(docker("run", "--rm", "-v", f"{volume}:/mm", "--entrypoint", PY, image, "-c", listing))
    k1, k2 = (r.rsplit("@", 1)[-1].replace(":", "-") for r in (d1, d2))
    assert set(got["dirs"]) == {k1, k2}, got  # two volume paths keyed D1 and D2
    assert got["dirs"][k1] == d1_sha and got["dirs"][k2] != d1_sha, got  # D1's file = D1's bundled map
    assert got["current"] == {"digest": k1, "sha256": d1_sha}, got
