"""ops/upgrade.sh with stub `cosign` and `docker` on PATH: order verify -> backup -> pull -> restart, and every
refusal stops before the pull (script-level halves of tasks 13.34, 13.44; the L2 halves need a signed registry)."""

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

STUB = """#!/bin/sh
echo "$(basename "$0") $*" >> "$STUB_LOG"
case "$(basename "$0") $*" in
  *"$STUB_FAIL"*) exit 1 ;;
esac
"""


def run(tmp_path: Path, fail: str = "never-matches", env_extra: str = "") -> tuple[int, list[str], str]:
    ops = tmp_path / "ops"
    ops.mkdir()
    shutil.copy(ROOT / "ops/upgrade.sh", ops / "upgrade.sh")
    (ops / ".env").write_text(f"KEYCONNECT_VERSION=0.9.1\nKEYCONNECT_REGISTRY=reg.test/kc\n{env_extra}")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("cosign", "docker"):
        (bin_dir / name).write_text(STUB)
        (bin_dir / name).chmod(0o755)
    log = tmp_path / "log"
    log.touch()
    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin", "STUB_LOG": str(log), "STUB_FAIL": fail}
    env.pop("KEYCONNECT_REGISTRY", None)
    cmd = ["sh", str(ops / "upgrade.sh")]
    p = subprocess.run(cmd, check=False, env=env, capture_output=True, text=True, timeout=30)
    return p.returncode, log.read_text().splitlines(), p.stderr


def test_verify_backup_pull_restart_in_order(tmp_path):
    code, log, _ = run(tmp_path)
    assert code == 0
    verified = [ln.split()[-1] for ln in log if ln.startswith("cosign verify")]
    names = ("api", "litellm", "keycloak", "backup", "installers")
    assert verified == [f"reg.test/kc/keyconnect-{n}:0.9.1" for n in names]
    assert all("--certificate-identity-regexp" in ln and "release" in ln for ln in log if ln.startswith("cosign"))
    rest = [ln for ln in log if ln.startswith("docker")]
    assert rest == [
        "docker compose exec -T backup /usr/local/bin/backup.sh now",
        "docker compose pull --quiet",
        "docker compose up -d --wait --remove-orphans",
    ]


def test_unsigned_image_stops_before_any_pull(tmp_path):
    code, log, err = run(tmp_path, fail="keyconnect-keycloak:0.9.1")
    assert code == 1 and "keyconnect-keycloak:0.9.1 does not verify" in err
    assert not [ln for ln in log if ln.startswith("docker")]


def test_other_identity_or_key(tmp_path):
    code, log, _ = run(tmp_path, env_extra="KEYCONNECT_COSIGN_KEY=/keys/cosign.pub\n")
    assert code == 0 and all("--key /keys/cosign.pub" in ln for ln in log if ln.startswith("cosign"))


def test_failed_backup_stops_before_pull(tmp_path):
    code, log, err = run(tmp_path, fail="backup.sh now")
    assert code == 1 and "pre-upgrade backup failed" in err
    assert not [ln for ln in log if "pull" in ln or " up " in ln]
