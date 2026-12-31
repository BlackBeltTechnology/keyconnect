"""CI legs of the deployment examples (modular-server-deployment 6.3, 7.x, 8.x, 10.2; design D10): each leg
copies an example as an operator would, applies CI settings (local or CI-built images, 127.0.0.1 binds, a test CA
instead of ACME, its own compose project), adds fixture modules for infrastructure the example expects outside
KeyConnect, then runs `deploy.sh check` and `up` (which ends with verify), checks the edge contract again
in-process with the auth service stopped (gate-down), runs the example's own checks and removes everything.

Run one leg: KC_EXAMPLE_TAG=s1 uv run pytest tests/examples -m examples -k behind-traefik
Run all in parallel: KC_EXAMPLE_TAG=s1 uv run pytest tests/examples -m examples -n 3 (each leg its own project, port
and subnet pair; 3 legs fit a 10-CPU Docker: Keycloak gets healthy within its 180 s start period). CI: one leg per
runner (.github/workflows/_examples.yml).
Images: KC_EXAMPLE_REGISTRY (default keyconnect-local) / KC_EXAMPLE_TAG (default s1, as ops/test-stack.sh 1 builds).
"""

import contextlib
import os
import pathlib
import re
import shutil
import socket
import subprocess
import tempfile
import time
import uuid

import pytest
from fixtures import front

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "docs/deploy/examples"
DEPLOY = ROOT / "ops/deploy.sh"
pytestmark = pytest.mark.examples


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def sh(*args: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=True, capture_output=True, text=True, **kw)


@pytest.fixture(scope="session")
def ci_ca(tmp_path_factory) -> pathlib.Path:
    """A CA plus one certificate naming kc.localhost and both admin hosts; lb.pem = cert + key (HAProxy)."""
    d = tmp_path_factory.mktemp("ca")
    ssl = lambda *a: sh("openssl", *a, cwd=d)  # noqa: E731
    # extensions spelled out: Python 3.13 verifies strictly (key identifiers, CA key usage), and LibreSSL (macOS
    # openssl) adds none by itself
    (d / "ca.cnf").write_text(
        "[req]\ndistinguished_name=dn\n[dn]\n[v3_ca]\nbasicConstraints=critical,CA:TRUE\n"
        "keyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n"
    )
    ssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=KeyConnect CI CA",
        "-config", "ca.cnf", "-extensions", "v3_ca", "-keyout", "ca.key", "-out", "ca.pem")  # fmt: skip
    ssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=kc.localhost", "-config", "ca.cnf",
        "-keyout", "privkey.pem", "-out", "c.csr")  # fmt: skip
    (d / "san.ext").write_text(
        "subjectAltName=DNS:kc.localhost,DNS:gateway.kc.localhost\n"
        "basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n"
        "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n"
    )
    ssl("x509", "-req", "-in", "c.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2",
        "-extfile", "san.ext", "-out", "cert.pem")  # fmt: skip
    (d / "fullchain.pem").write_text((d / "cert.pem").read_text() + (d / "ca.pem").read_text())
    (d / "lb.pem").write_text((d / "fullchain.pem").read_text() + (d / "privkey.pem").read_text())
    for f in d.iterdir():
        f.chmod(0o644)
    # containers that drop root (HAProxy uid 99, Traefik, nginx workers) read these through a bind mount: on Linux
    # every parent of pytest's 0700 temp dirs must be traversable (Docker Desktop on macOS ignores host modes)
    top = pathlib.Path(tempfile.gettempdir()).resolve()
    for p in (d.resolve(), *d.resolve().parents):
        if p == top or p == p.parent or p.stat().st_uid != os.getuid():
            break
        p.chmod(p.stat().st_mode | 0o111)
    return d


class Leg:
    """One example deployed in a temporary copy."""

    def __init__(self, name: str, tmp: pathlib.Path, ca: pathlib.Path):
        self.name, self.tmp, self.ca = name, tmp, ca
        self.project = f"kcex-{name}-{uuid.uuid4().hex[:4]}"
        self.port = free_port()
        self.front_net, self.client_net = f"{self.project}-front", f"{self.project}-clients"
        shutil.copytree(EXAMPLES / name, tmp / name, symlinks=False)
        shutil.copytree(EXAMPLES / "_shared", tmp / "_shared", symlinks=False)
        self.setup = tmp / name / "setup.toml"
        # secrets as an operator keeps them: .env next to the setup (the dev secrets of ops/.env)
        (tmp / name / ".env").write_text("".join(f"{k}={v}\n" for k, v in _secrets().items()))
        self.fixtures: list[str] = []
        self.infra: pathlib.Path | None = None
        self.env = {
            "KEYCONNECT_PYTHON": os.environ.get("KEYCONNECT_PYTHON") or shutil.which("python3.13") or _uv_python(),
            "KEYCONNECT_COMPOSE_PROJECT": self.project,
            "KEYCONNECT_REGISTRY": os.environ.get("KC_EXAMPLE_REGISTRY", "keyconnect-local"),
            # CI and local runs use local builds (not signed); a registry (KC_EXAMPLE_REGISTRY with a host) is checked
            "KEYCONNECT_LOCAL_IMAGES": _local_prefix(os.environ.get("KC_EXAMPLE_REGISTRY", "keyconnect-local")),
            "KEYCONNECT_IMAGE_TAG": os.environ.get("KC_EXAMPLE_TAG", "s1"),
            "KEYCONNECT_VERSION": "dev",
            "KEYCONNECT_INSTALLERS": "none",
            # sign-up mail (keyconnect-owns-membership): required by the Keycloak modules; nothing is sent in a leg
            "KEYCLOAK_SMTP_HOST": "smtp.example.com",
            "KEYCLOAK_SMTP_FROM": "keyconnect@example.com",
            "KEYCONNECT_PUBLIC_URL": f"https://kc.localhost:{self.port}",
            "KEYCONNECT_VERIFY_CONNECT": f"127.0.0.1:{self.port}",
            "KEYCONNECT_VERIFY_CA": str(ca / "ca.pem"),
            "KEYCONNECT_BACKUP_PATH": "",
            "KEYCONNECT_CONFIG_DIR": "",
        }

    def edge_published(self, tls: str) -> None:
        """The example's own edge publishes HTTPS on the leg's port."""
        self.env |= {
            "KEYCONNECT_EDGE_BIND_HTTPS": f"127.0.0.1:{self.port}",
            "KEYCONNECT_EDGE_BIND_HTTP": "",
            "KEYCONNECT_TLS": tls,
        }
        if tls == "internal":
            self.env["KEYCONNECT_VERIFY_CA"] = "root.crt"  # the edge module copies its CA there
        if tls == "files":
            self.env |= {
                "KEYCONNECT_TLS_CERT": str(self.ca / "fullchain.pem"),
                "KEYCONNECT_TLS_KEY": str(self.ca / "privkey.pem"),
            }

    def behind(self, kind: str) -> None:
        """A fixture front proxy owns the leg's port; the example's edge is reached on the front network."""
        d = self.tmp / "_fixtures" / f"front-{kind}"
        args = (d, self.front_net, self.client_net, self.port, self.ca)
        example = self.tmp / self.name
        if kind == "traefik":
            text = (example / "traefik/keyconnect.yml").read_text().replace("keyconnect.example.com", "kc.localhost")
            # every router: the CI certificate (default store) instead of a resolver
            text = re.sub(r"\n\s*certResolver:.*", "", text).replace("tls:\n", "tls: {}\n")
            cert = "{certFile: /certs/fullchain.pem, keyFile: /certs/privkey.pem}"
            text += f"tls:\n  stores:\n    default:\n      defaultCertificate: {cert}\n"
            front.traefik(*args, text)
        elif kind == "caddy":
            block = (example / "Caddyfile.front").read_text().replace("keyconnect.example.com", "kc.localhost")
            block = block.replace("{\n", "{\n\ttls /certs/fullchain.pem /certs/privkey.pem\n", 1)
            front.caddy(*args, block)
        else:
            front.haproxy(*args, (example / "haproxy.cfg").read_text())
        self.fixtures.append(f"../_fixtures/front-{kind}")
        self.env |= {
            "KEYCONNECT_EDGE_NETWORK": self.front_net,
            "KEYCONNECT_TRUSTED_PROXIES": front.Nets.reserve(self.port).front,
            "KEYCONNECT_EDGE_BIND_HTTP": "",
            "KEYCONNECT_EDGE_BIND_HTTPS": "",
            "KEYCONNECT_TLS": "off",
        }

    def _write_setup(self) -> None:
        """Outside infrastructure (fixture modules) is its own setup, deployed before the example (the example's
        preflight checks it, as on a real host); same compose project, so same network."""
        if not self.fixtures:
            return
        infra = self.tmp / "_infra"
        infra.mkdir(exist_ok=True)
        mods = "".join(f'  "{f}",\n' for f in self.fixtures)
        (infra / "setup.toml").write_text(f'[setup]\nname = "infra"\nmodules = [\n{mods}]\n')
        shutil.copy(self.setup.parent / ".env", infra / ".env")
        self.infra = infra / "setup.toml"

    def run(self, command: str, *args: str, check: bool = True, setup: pathlib.Path | None = None):
        env = {**os.environ, **self.env}
        argv = [str(DEPLOY), command, str(setup or self.setup), *args]
        r = subprocess.run(argv, env=env, capture_output=True, text=True, check=False)
        if check and r.returncode != 0:
            raise AssertionError(
                f"deploy.sh {command} failed ({r.returncode}):\n{r.stdout[-4000:]}\n{r.stderr[-3000:]}"
                f"{self._failed_containers()}"
            )
        return r

    def _failed_containers(self) -> str:
        """The last log lines of every exited or unhealthy container of the leg (CI shows why, not only that)."""
        ps = subprocess.run(
            ["docker", "ps", "-a", "--filter", f"label=com.docker.compose.project={self.project}",
             "--format", "{{.Names}}\t{{.State}}\t{{.Status}}"],
            capture_output=True, text=True, check=False,
        ).stdout  # fmt: skip
        out = ""
        for line in ps.splitlines():
            name, state, status = [*line.split("\t"), "", ""][:3]
            if state != "running" or "unhealthy" in status:
                logs = subprocess.run(
                    ["docker", "logs", "--tail", "40", name], capture_output=True, text=True, check=False
                )
                out += f"\n--- {name} ({status})\n{(logs.stdout + logs.stderr)[-3000:]}"
        return out

    def compose(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["docker", "compose", "-p", self.project, *args], capture_output=True, text=True, check=False
        )

    def verify_with_gate_down(self) -> dict[str, list[str]]:
        """The contract in-process, with the auth service stopped once (fail closed, error-log redaction)."""
        from kcdeploy import resolve, verify
        from kcdeploy.verify.checks import Ctx

        with _environ(self.env):
            plan = resolve.plan(self.setup)
            since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

            def gate_down():
                self.compose("stop", "keyconnect-api")

                def restore():
                    self.compose("start", "keyconnect-api")
                    _wait(lambda: "healthy" in self.compose("ps", "keyconnect-api").stdout, 120)

                return restore

            results = verify.run(Ctx(verify.target(plan), verify.edge_logs(plan, since), gate_down))
        return {r.rule: r.failures for r in results if not r.ok}

    def cleanup(self) -> None:
        try:
            self._cleanup()
        finally:
            front.Nets.release(self.port)

    def _cleanup(self) -> None:
        self.run("down", check=False)
        if self.infra:
            self.run("down", check=False, setup=self.infra)
        label = f"label=com.docker.compose.project={self.project}"
        ids = sh("docker", "volume", "ls", "-q", "-f", label).stdout.split()
        if ids:
            subprocess.run(["docker", "volume", "rm", "-f", *ids], capture_output=True, check=False)
        for net in (f"{self.project}_default", self.front_net, self.client_net):
            subprocess.run(["docker", "network", "rm", net], capture_output=True, check=False)


def _local_prefix(registry: str) -> str:
    """The registry as KEYCONNECT_LOCAL_IMAGES when it is a local name (keyconnect-local), else '' (checked)."""
    return registry if "/" not in registry and "." not in registry and ":" not in registry else ""


def _uv_python() -> str:
    return sh("uv", "python", "find", ">=3.11").stdout.strip()


def _secrets() -> dict[str, str]:
    env = {}
    for line in (ROOT / "ops/.env").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k] = v
    return {k: v for k, v in env.items() if not k.startswith("KEYCONNECT_") or "SECRET" in k or k.endswith("_KEY")}


@contextlib.contextmanager
def _environ(env: dict[str, str]):
    old = dict(os.environ)
    os.environ.update(env)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(old)


def _wait(predicate, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        time.sleep(2)


def deployed(leg: Leg) -> None:
    leg._write_setup()
    if leg.infra:
        leg.run("up", setup=leg.infra)
    leg.run("check")
    up = leg.run("up")
    assert "verify: all 12 rules passed" in up.stdout, up.stdout[-3000:]
    failed = leg.verify_with_gate_down()
    assert not failed, failed


@pytest.fixture
def leg(request, tmp_path, ci_ca):
    legs: list[Leg] = []

    def make(name: str) -> Leg:
        legs.append(Leg(name, tmp_path, ci_ca))
        return legs[-1]

    yield make
    for lg in legs:
        lg.cleanup()


# ---------------------------------------------------------------------------------------------------- legs


def test_single_host(leg):
    lg = leg("single-host")
    lg.edge_published("internal")
    deployed(lg)
    services = set(lg.compose("ps", "--format", "{{.Service}}").stdout.split())
    assert services == {"postgres", "redis", "redis-kc", "keycloak", "keyconnect-api", "litellm", "proxy", "backup"}


def test_own_certs(leg):
    lg = leg("own-certs")
    lg.edge_published("files")
    deployed(lg)
    # no port 80 here: LiteLLM's own redirect in the admin sign-in must stay on https
    code = (
        "import http.client as h; c = h.HTTPConnection('127.0.0.1', 4000); "
        "c.request('GET', '/sso/key/generate/', headers={'Host': 'gateway.test', 'X-Forwarded-Proto': 'https'}); "
        "print(c.getresponse().headers['location'])"
    )
    out = lg.compose("exec", "-T", "litellm", "python", "-c", code)
    where = out.stdout.strip()  # absolute on https, or relative: the browser stays where it is
    assert where.startswith("https://") or (where.startswith("/") and not where.startswith("//")), out


def test_caddy_edge_import(leg):
    lg = leg("caddy-edge-import")
    lg.edge_published("internal")
    deployed(lg)


def test_caddy_edge_import_without_the_global_error_log_lines_fails(leg):
    lg = leg("caddy-edge-import")
    lg.edge_published("internal")
    cf = lg.setup.parent / "Caddyfile"
    cf.write_text(re.sub(r"\n\tlog default \{.*?\n\t\}\n", "\n", cf.read_text(), count=1, flags=re.S))
    assert "log default" not in cf.read_text()
    lg._write_setup()
    up = lg.run("up", check=False)  # no fixtures in this leg
    failed = lg.verify_with_gate_down() if up.returncode == 0 else {"up": [up.stdout[-500:]]}
    assert "log-redaction" in failed, failed


def test_traefik_edge(leg):
    lg = leg("traefik-edge")
    lg.edge_published("files")
    deployed(lg)


def test_nginx_edge(leg):
    lg = leg("nginx-edge")
    lg.edge_published("files")
    deployed(lg)


def in_client(lg: Leg, ip: str) -> list[str]:
    """argv prefix: python in a container at `ip` on the client network, kc.localhost = the front proxy."""
    image = f"{lg.env['KEYCONNECT_REGISTRY']}/keyconnect-api:{lg.env['KEYCONNECT_IMAGE_TAG']}"
    net = [
        "--network",
        lg.client_net,
        "--ip",
        ip,
        "--add-host",
        f"kc.localhost:{front.Nets.reserve(lg.port).client_ip(10)}",
    ]
    return [
        "docker",
        "run",
        "--rm",
        *net,
        "-v",
        f"{lg.ca / 'ca.pem'}:/ca.pem:ro",
        "--entrypoint",
        "/venv/bin/python",
        image,
    ]


def _ip_limited(lg: Leg, ip: str, n: int) -> list[int]:
    """`n` requests with an unknown API key from a client container at `ip` on the client network."""
    url = "https://kc.localhost/v1/models"
    script = (
        "import ssl,urllib.request as u,urllib.error as e\n"
        "ctx=ssl.create_default_context(cafile='/ca.pem')\n"
        f"for i in range({n}):\n"
        f"  r=u.Request('{url}',headers={{'Authorization':'Bearer sk-unknown-%d'%i}})\n"
        "  try: print(u.urlopen(r,context=ctx).status)\n"
        "  except e.HTTPError as x: print(x.code)\n"
    )
    out = sh(*in_client(lg, ip), "-c", script).stdout
    return [int(x) for x in out.split()]


def test_behind_traefik(leg):
    lg = leg("behind-traefik")
    lg.behind("traefik")
    deployed(lg)
    a = _ip_limited(lg, front.Nets.reserve(lg.port).client_ip(21), 40)
    assert 429 in a, a  # unknown keys per client IP (default 30 per minute)
    b = _ip_limited(lg, front.Nets.reserve(lg.port).client_ip(22), 1)
    assert b == [401], b  # another client is not limited by the first one's misses


def test_behind_caddy(leg):
    lg = leg("behind-caddy")
    lg.behind("caddy")
    deployed(lg)


def test_behind_load_balancer(leg):
    lg = leg("behind-load-balancer")
    lg.behind("haproxy")
    deployed(lg)
    marker = f"/api/web/lbcheck-{uuid.uuid4().hex[:8]}"
    script = (
        "import ssl,urllib.request as u\n"
        f"try: u.urlopen('https://kc.localhost{marker}',context=ssl.create_default_context(cafile='/ca.pem'))\n"
        "except Exception: pass\n"
    )
    client = front.Nets.reserve(lg.port).client_ip(24)
    sh(*in_client(lg, client), "-c", script)
    logs = lg.compose("logs", "keyconnect-api").stdout
    line = next((ln for ln in logs.splitlines() if marker in ln), "")
    assert f"{client}:" in line, line  # the client, from the LB's X-Forwarded-For; not the LB (front .10)


def services(lg: Leg, *which: str) -> None:
    """Fixture services standing in for the operator's Postgres / Redis / Keycloak."""
    base = lg.tmp / "_fixtures"
    if "postgres" in which:
        front.postgres(base / "corp-postgres", lg.ca, ROOT / "ops/postgres/init-databases.sh")
        lg.fixtures.append("../_fixtures/corp-postgres")
    if "redis" in which:
        front.redis(base / "corp-redis")
        lg.fixtures.append("../_fixtures/corp-redis")
        with (lg.setup.parent / ".env").open("a") as f:
            f.write("REDIS_CACHE_PASSWORD=ci-cache-pw\nREDIS_LEDGER_PASSWORD=ci-ledger-pw\n")
    if "keycloak" in which:
        front.keycloak(base / "corp-keycloak", lg.tmp / "_shared")
        lg.fixtures.append("../_fixtures/corp-keycloak")


def test_external_postgres(leg):
    lg = leg("external-postgres")
    services(lg, "postgres")
    lg.edge_published("internal")
    deployed(lg)
    names = set(lg.compose("ps", "--format", "{{.Service}}").stdout.split())
    assert "postgres" not in names and "corp-postgres" in names


def test_external_redis(leg):
    lg = leg("external-redis")
    services(lg, "redis")
    lg.edge_published("internal")
    deployed(lg)


def test_external_keycloak(leg):
    lg = leg("external-keycloak")
    services(lg, "keycloak")
    lg.edge_published("internal")
    deployed(lg)


def test_external_keycloak_without_the_theme_fails_check(leg):
    """identity "External Keycloak prerequisites": a Keycloak without the KeyConnect login theme is named at check,
    before anything starts (no event listener is needed any more, keyconnect-owns-membership)."""
    lg = leg("external-keycloak")
    services(lg, "keycloak")
    compose = lg.tmp / "_fixtures/corp-keycloak/compose.yaml"
    alias = "    networks: {default: {aliases: [idp.corp.internal]}}\n"
    no_theme = (
        # the final image has no KC_DB/... ENV (only the builder stage had them): rebuild with the same options
        "rm -rf /opt/keycloak/themes/keyconnect && /opt/keycloak/bin/kc.sh build --db=postgres"
        " --health-enabled=true --http-relative-path=/auth"
        " && exec /opt/keycloak/bin/kc.sh start --optimized --import-realm"
    )
    entry = f'    entrypoint: ["sh", "-c", "{no_theme}"]\n    user: root\n'  # the theme files belong to root
    compose.write_text(compose.read_text().replace(alias, alias + entry, 1))
    lg.edge_published("internal")
    lg._write_setup()
    lg.run("up", setup=lg.infra)
    r = lg.run("check", check=False)
    assert r.returncode == 1 and "login theme keyconnect missing" in r.stderr, r.stderr


def test_all_external(leg):
    lg = leg("all-external")
    services(lg, "postgres", "redis", "keycloak")
    lg.edge_published("internal")
    deployed(lg)
    ours = {"keyconnect-api", "litellm", "proxy"}
    names = set(lg.compose("ps", "--format", "{{.Service}}").stdout.split())
    assert ours <= names and not names - ours - {
        "corp-postgres",
        "corp-cache",
        "corp-ledger",
        "corp-idp",
        "corp-idp-db",
    }


def test_litellm_replicas(leg):
    lg = leg("litellm-replicas")
    lg.edge_published("internal")
    deployed(lg)
    names = set(lg.compose("ps", "--format", "{{.Service}}").stdout.split())
    assert {"litellm", "litellm-2"} <= names


def test_no_backup(leg):
    lg = leg("no-backup")
    lg.edge_published("internal")
    deployed(lg)
    r = lg.run("upgrade", check=False)
    assert r.returncode == 1 and "--no-backup" in r.stderr
