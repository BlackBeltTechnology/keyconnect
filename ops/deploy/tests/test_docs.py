"""3.7: the minimal module documented in docs/deploy.md passes `deploy.sh check` as written."""

import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[3]


def blocks() -> dict[str, str]:
    text = (ROOT / "docs" / "deploy.md").read_text().split("## 12. Deployment script, setups and modules", 1)[1]
    found = {}
    for body in re.findall(r"```(?:toml|sh)\n(.*?)```", text, re.S):
        first, _, rest = body.partition("\n")
        if first.startswith("# ") and ("/" in first or first == "# setup.toml"):
            found[first[2:].strip()] = rest
    return found


def test_documented_minimal_module_checks(tmp_path):
    b = blocks()
    assert {"setup.toml", "modules/hello/module.toml", "modules/hello/hooks/up"} <= set(b)
    (tmp_path / "setup.toml").write_text(b["setup.toml"])
    (tmp_path / ".env").write_text("PG_PASSWORD_KEYCONNECT=pw\n")
    mod = tmp_path / "modules" / "hello"
    (mod / "hooks").mkdir(parents=True)
    (mod / "module.toml").write_text(b["modules/hello/module.toml"])
    up = mod / "hooks" / "up"
    up.write_text(b["modules/hello/hooks/up"])
    up.chmod(0o755)
    r = subprocess.run(
        ["sh", str(ROOT / "ops" / "deploy.sh"), "check", str(tmp_path / "setup.toml")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stderr
    assert "check: ok (1 modules, 2 slots)" in r.stdout
