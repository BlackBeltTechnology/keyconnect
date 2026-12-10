"""L2: API key secrets are shown once, the LiteLLM master key stays in two services (identity).
WP-sync, tasks 5.45, 5.48, 5.49.

A real web session (`Browser.sign_in`) and kc-desktop bearer (`Person`) GET every `/api/web/*` and `/api/app/*`
read route; Postgres is dumped with `pg_dump` and redis-kc read key by key.
"""

import json
import re
import subprocess

import httpx
import pytest
import redis
from kcstack import COMPOSE, IMAGE_TAG, PROXY, REDIS_KC_PORT, ROOT
from test_sharing_api import account, people
from test_sync_events import admin_client, full_sync, new_group
from test_websec_bff import Browser

WEB_GETS = [
    "/api/web/me",
    "/api/web/access",
    "/api/web/keys",
    "/api/web/devices",
    "/api/web/accounts",
    *(f"/api/web/kpi/{t}?scope=me&range=24h" for t in ("overview", "cost", "performance", "reliability")),
]
APP_GETS = [
    "/api/app/me",
    "/api/app/providers",
    "/api/app/accounts",
    "/api/app/gifts",
    "/api/app/queue",
    "/api/app/group/accounts",
    "/api/app/asks",
]


@pytest.fixture(scope="module")
def kca(stack) -> httpx.Client:
    return admin_client(stack)


@pytest.fixture(scope="module")
def ana(kca):
    gid = new_group(kca, "secrets")
    full_sync()
    p = people(kca, gid, "Ana")[0]
    account(p)
    b = Browser()
    b.sign_in(p.username, p.password)
    return p, b


def bodies(p, b: Browser) -> dict[str, str]:
    answers = {path: b.get(path) for path in WEB_GETS} | {path: p.req("GET", path) for path in APP_GETS}
    assert {path: r.status_code for path, r in answers.items() if r.status_code != 200} == {}
    return {path: r.text for path, r in answers.items()}


def redis_kc_text(r: redis.Redis) -> str:
    parts = []
    for k in r.scan_iter(count=1000):
        t = r.type(k)
        if t == "string":
            parts.append(str(r.get(k)))
        elif t == "hash":
            parts.append(json.dumps(r.hgetall(k)))
        elif t == "list":
            parts.append(json.dumps(r.lrange(k, 0, -1)))
        elif t == "set":
            parts.append(json.dumps(sorted(r.smembers(k))))
        elif t == "zset":
            parts.append(json.dumps(r.zrange(k, 0, -1)))
        elif t == "stream":
            parts.append(str(r.xrange(k)))
        parts.append(k)
    return "\n".join(parts)


def test_secret_is_in_no_response_or_dump(ana):
    """E330 (5.45): key secret S created -> 0 occurrences in every web/app GET body, the Postgres dump and
    redis-kc."""
    p, b = ana
    r = b.post("/api/web/keys", json={"name": "laptop"}, headers={"X-CSRF-Token": b.csrf()})
    assert r.status_code == 201, r.text
    secret = r.json()["secret"]
    hits = [path for path, text in bodies(p, b).items() if secret in text]
    assert hits == []
    dump = subprocess.run(
        [*COMPOSE, "exec", "-T", "postgres", "pg_dump", "-U", "postgres", "keyconnect"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "CREATE TABLE" in dump and secret not in dump
    rkc = redis.Redis(port=REDIS_KC_PORT, decode_responses=True)
    assert secret not in redis_kc_text(rkc)


def test_master_key_only_in_litellm_and_keyconnect_api(ana, stack):
    """E334 (5.49): the master key is in the env of the LiteLLM replicas and keyconnect-api only; 0
    occurrences in /healthz, /api/public/config and the web/app responses."""
    master = stack["LITELLM_MASTER_KEY"]
    ids = subprocess.run([*COMPOSE, "ps", "-aq"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    holders = set()
    for cid in ids.split():
        info = json.loads(
            subprocess.run(["docker", "inspect", cid], capture_output=True, text=True, check=True).stdout
        )[0]
        service = info["Config"]["Labels"]["com.docker.compose.service"]
        if any(master in e for e in info["Config"]["Env"] or []):
            holders.add(service)
    allowed = {"litellm", "litellm-b", "keyconnect-api", "api-b", "api-c"}  # api-b, api-c: keyconnect-api replicas
    assert holders <= allowed and "keyconnect-api" in holders, holders
    p, b = ana
    texts = {path: httpx.get(f"{PROXY}{path}").text for path in ("/healthz", "/api/public/config")}
    texts |= bodies(p, b)
    assert [path for path, t in texts.items() if master in t] == []


BUNDLE = ROOT / "client/src-tauri/target/release/bundle"


def _env_secrets() -> dict[str, bytes]:
    """The test secrets of `ops/.env` (OIDC client secrets, DB passwords, encryption key, HMAC secret, ...)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("image_secret_scan", ROOT / ".github/scripts/image_secret_scan.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.secrets([str(ROOT / "ops/.env"), str(ROOT / "ops/.backup-identity.txt")])


def test_images_hold_no_test_secret(stack):
    """E333 (5.48, images): the stack's images built with the known test secrets -> 0 matches in every layer, the
    environment and the history (the release.yml `integration` scan, `.github/scripts/image_secret_scan.py`)."""
    tag = IMAGE_TAG
    p = subprocess.run(
        [
            "python3",
            ".github/scripts/image_secret_scan.py",
            "--env",
            "ops/.env",
            "--env",
            "ops/.backup-identity.txt",
            *(f"keyconnect/{i}:{tag}" for i in ("api", "litellm", "keycloak", "backup")),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p.returncode == 0, p.stdout[-2000:] + p.stderr[-2000:]
    assert "0 findings in 4 images" in p.stdout + p.stderr


# A key-like `sk-` string: not inside a word (`ask-pick`, `task--background` are UI strings, not keys).
SK_STRING = re.compile(rb"(?<![A-Za-z0-9_])sk-[A-Za-z0-9_-]{3,}")


def test_sk_pattern_finds_keys_not_words():
    assert SK_STRING.search(b'"sk-1234abcd"') and SK_STRING.search(b"key=sk-ant-x9z")
    assert not SK_STRING.search(b"featuresask-pick") and not SK_STRING.search(b"Ask--background task-sk")


def test_desktop_bundle_holds_no_secret_and_no_sk_string():
    """E333 (5.48, desktop): the built desktop app bundle -> 0 test secret values and no string starting `sk-`.
    Scans the unpacked bundle files (`.app` tree, AppImage/deb/rpm/msi/exe as raw bytes); a dmg is compressed and
    is covered by the `.app` it packs."""
    files = [
        f
        for f in BUNDLE.rglob("*")
        if f.is_file() and f.suffix not in (".dmg", ".icns", ".sh") and "share" not in f.relative_to(BUNDLE).parts
    ]
    if not files:
        pytest.skip("no desktop bundle: `npx --prefix client tauri build` first (WP-desktop)")
    values = _env_secrets()
    assert values
    sk = SK_STRING
    found = []
    for f in files:
        data = f.read_bytes()
        found += [f"{f.name}: {name}" for name, v in values.items() if v in data]
        found += [f"{f.name}: sk- string" for _ in sk.finditer(data)][:1]
    assert found == []
