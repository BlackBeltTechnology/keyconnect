"""L2 E4017 (13.23): with `minAppVersion` 1.0.0 (KEYCONNECT_MIN_APP_VERSION), `/api/app/accounts` through Caddy
with a real kc-desktop token answers 426 for no header, `abc` and `1.0.0-rc.1`, 200 for `1.0.0` and
`1.0.1-rc.1`. Recreates keyconnect-api with the setting and restores it afterwards."""

import subprocess
import tempfile

import httpx
import yaml
from kcstack import COMPOSE, PROXY, ROOT
from test_websec_bff import admin, desktop_token, group, user  # noqa: F401 (fixtures)


def up_api(*files: str) -> None:
    extra = [a for f in files for a in ("-f", f)]
    subprocess.run([*COMPOSE, *extra, "up", "-d", "--wait", "--no-deps", "keyconnect-api"], cwd=ROOT, check=True)


def test_app_version_header_rules(user):  # noqa: F811
    token = desktop_token(user)
    with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:
        yaml.safe_dump({"services": {"keyconnect-api": {"environment": {"KEYCONNECT_MIN_APP_VERSION": "1.0.0"}}}}, f)
        f.flush()
        try:
            up_api(f.name)
            got = {}
            for version in (None, "abc", "1.0.0-rc.1", "1.0.0", "1.0.1-rc.1"):
                h = {"Authorization": f"Bearer {token}"} | ({"X-KeyConnect-App": version} if version else {})
                got[version] = httpx.get(f"{PROXY}/api/app/accounts", headers=h, timeout=30).status_code
        finally:
            up_api()
    assert got == {None: 426, "abc": 426, "1.0.0-rc.1": 426, "1.0.0": 200, "1.0.1-rc.1": 200}
