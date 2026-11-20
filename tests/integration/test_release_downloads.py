"""L2 installers and updates through Caddy (release-deployment): signed 5-minute installer URLs behind a session
(13.22, 13.39), public update manifest and files (13.40), API version header and old apps on the manifest (13.41),
`installers-init` replacing exactly one version's directory (13.38).

Release files are written into the slot's `downloads` volume under the api's version (`dev` in the test stack)."""

import json
import os
import subprocess
from urllib.parse import urlsplit

import httpx
import pytest
from kcstack import PROXY, ROOT
from test_websec_bff import Browser, admin, desktop_token, group, user  # noqa: F401 (fixtures)

V = "dev"  # KEYCONNECT_VERSION of the test stack's keyconnect-api
ARCHES = ("x64", "arm64")
UPDATES = [f"KeyConnect-{V}-{a}.{f}" for a in ARCHES for f in ("app.tar.gz", "AppImage")]
UPDATES += [f"KeyConnect-Setup-{V}-{a}.exe" for a in ARCHES]
DEBS = [f"keyconnect_{V}_{a}.deb" for a in ("amd64", "arm64")]
FILES = [f"KeyConnect-{V}-{a}.{f}" for a in ARCHES for f in ("dmg", "app.tar.gz", "AppImage")] + ["SHA256SUMS"]
FILES += [f"KeyConnect-Setup-{V}-{a}.exe" for a in ARCHES] + [f"KeyConnect-{V}-{a}-portable.zip" for a in ARCHES]
FILES += DEBS + [f"{u}.sig" for u in UPDATES]
FILES += [f"{n}.asc" for n in DEBS + [f"KeyConnect-{V}-{a}.AppImage" for a in ARCHES]] + ["keyconnect-gpg.asc"]
BUSYBOX = "busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
DMG = f"KeyConnect-{V}-arm64.dmg"


def volume() -> str:
    return f"{os.environ.get('COMPOSE_PROJECT_NAME', 'keyconnect')}_downloads"


def sh(script: str, vol: str | None = None) -> str:
    cmd = ["docker", "run", "--rm", "-v", f"{vol or volume()}:/downloads", BUSYBOX, "sh", "-c", script]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


@pytest.fixture(scope="module")
def release(stack):
    writes = " && ".join(f"echo -n {n} > /downloads/{V}/{n}" for n in FILES)
    sh(f"mkdir -p /downloads/{V} && {writes}")
    yield
    sh(f"rm -rf /downloads/{V}/* && mkdir -p /downloads/{V}")


def _signed_in(user) -> Browser:  # noqa: F811
    b = Browser()
    b.sign_in(user["username"], user["password"])
    return b


def _dmg_url(b: Browser) -> str:
    body = b.get("/api/web/downloads").json()
    assert body["version"] == V and len(body["installers"]) == 10
    u = urlsplit(next(i for i in body["installers"] if i["file_name"] == DMG)["url"])
    return f"{u.path}?{u.query}"


def test_signed_url_lifetime_and_session(release, user, clock):  # noqa: F811
    """E4016 (13.22): 4m59s with session delivers, 5m01s refused, no session refused."""
    b = _signed_in(user)
    url = _dmg_url(b)
    clock.advance(4 * 60 + 59)
    r = b.get(url)
    assert r.status_code == 200 and r.content == DMG.encode()
    clock.advance(2)
    assert b.get(url).status_code in (401, 403)
    clock.reset()
    url = _dmg_url(b)
    clock.advance(60)
    assert httpx.get(PROXY + url).status_code in (401, 403)


def test_tampered_signed_urls_refused(release, user):  # noqa: F811
    """X431 (13.39): another file, another version, a later `expires`, `/../` segments: all refused."""
    b = _signed_in(user)
    url = _dmg_url(b)
    exp = urlsplit(url).query.split("expires=")[1].split("&")[0]
    variants = [
        url.replace(DMG, f"KeyConnect-Setup-{V}-x64.exe"),
        url.replace(f"/downloads/{V}/", "/downloads/0.8.0/"),
        url.replace(f"expires={exp}", f"expires={int(exp) + 3600}"),
        url.replace(f"/downloads/{V}/", f"/downloads/{V}/../../updates/{V}/"),
        url.replace(f"/downloads/{V}/{DMG}", f"/downloads/{V}/../{V}/x/../{DMG.replace('dmg', 'deb')}"),
    ]
    for v in variants:
        assert b.get(v).status_code in (400, 401, 403, 404), v
    assert b.get(url).status_code == 200  # the original still works


def test_public_manifest_and_update_files(release):
    """X432 (13.40) / X433 (13.41): no session; manifest and update file 200 with this server's URLs; an installer
    name under /updates 404; every response carries X-KeyConnect-API; an old app gets the manifest."""
    r = httpx.get(f"{PROXY}/updates/latest.json", headers={"X-KeyConnect-App": "0.0.1"})
    assert r.status_code == 200 and r.headers["x-keyconnect-api"]
    m = r.json()
    assert len(m["platforms"]) == 6
    for p in m["platforms"].values():
        assert p["url"].startswith(f"{PROXY}/updates/{V}/")
    ai = httpx.get(m["platforms"]["linux-x86_64"]["url"])
    assert ai.status_code == 200 and ai.content == f"KeyConnect-{V}-x64.AppImage".encode()
    assert m["platforms"]["linux-x86_64"]["signature"] == f"KeyConnect-{V}-x64.AppImage.sig"
    assert httpx.get(f"{PROXY}/updates/{V}/{DMG}").status_code == 404
    for path, status in (("/healthz", 200), ("/api/web/me", 401), ("/api/web/nope", 404)):
        r = httpx.get(PROXY + path)
        assert r.status_code == status and r.headers["x-keyconnect-api"], path


def test_426_carries_api_version(user):  # noqa: F811
    token = desktop_token(user)
    r = httpx.get(f"{PROXY}/api/app/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 426 and r.headers["x-keyconnect-api"]


def test_installers_init_replaces_exactly_one_version(stack):
    """X430 (13.38): a half-copied 0.9.0 directory (killed run, stale file) next to 0.8.0; rerunning the production
    `installers-init` command leaves exactly the 0.9.0 image set and 0.8.0 unchanged."""
    env = {**os.environ, "KEYCONNECT_VERSION": "0.9.0", "KEYCONNECT_DOMAIN": "kc.test"}
    out = subprocess.run(
        [
            "docker",
            "compose",
            "--project-directory",
            str(ROOT / "ops"),
            "--env-file",
            str(ROOT / "ops/.env.example"),
            "-f",
            str(ROOT / "ops/compose.yaml"),
            "-f",
            str(ROOT / "ops/compose.prod.yaml"),
            "config",
            "--format",
            "json",
        ],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout
    command = json.loads(out)["services"]["installers-init"]["command"]
    vol = f"kc-release-test-{os.getpid()}"
    tag = f"kc-release-test-installers:{os.getpid()}"
    subprocess.run(["docker", "volume", "create", vol], check=True, capture_output=True)
    try:
        build = f"FROM {BUSYBOX}\nRUN mkdir /installers && cd /installers && echo a > keyconnect_0.9.0_amd64.deb"
        build += " && echo b > SHA256SUMS\n"
        subprocess.run(
            ["docker", "build", "-q", "-t", tag, "-"], input=build, check=True, capture_output=True, text=True
        )
        sh(
            "mkdir -p /downloads/0.8.0 /downloads/0.9.0 && echo old > /downloads/0.8.0/keep.deb"
            " && echo stale > /downloads/0.9.0/stale.AppImage && echo a > /downloads/0.9.0/SHA256SUMS.partial",
            vol,
        )
        subprocess.run(["docker", "run", "--rm", "-v", f"{vol}:/downloads", tag, *command], check=True)
        listing = sh("cd /downloads && find . -type f | sort && cat 0.8.0/keep.deb", vol).split()
        assert listing == ["./0.8.0/keep.deb", "./0.9.0/SHA256SUMS", "./0.9.0/keyconnect_0.9.0_amd64.deb", "old"]
    finally:
        subprocess.run(["docker", "volume", "rm", "-f", vol], capture_output=True, check=False)
        subprocess.run(["docker", "rmi", "-f", tag], capture_output=True, check=False)
