# ruff: noqa: E501 (embedded compose YAML keeps whole command lines)
"""Fixture modules standing in for infrastructure an example expects outside KeyConnect (design D10): a Traefik,
a Caddy or an HAProxy in front, on a network with a fixed subnet (the example's trusted proxies), plus a client
network for clients with distinct addresses. Written into the copied setup by the runner; never part of an
example."""

import os
import pathlib
import re
import subprocess
import tempfile
import textwrap
from typing import ClassVar

WRAP = '#!/bin/sh\nexec "$KC_DEPLOY_MODULE_DIR/../../_shared/lib/compose-hook" "$@"\n'


class Nets:
    """The two fixed-subnet networks of one leg: front (front proxy <-> the example's edge) and clients (test
    clients -> front proxy), 10.<n>.0.0/24 and 10.<n>.1.0/24 for one n in 200..249. Legs run in parallel (xdist),
    so a leg reserves its n: an exclusive lock file (`reserve`, released by `release`) and no Docker network on it
    yet. The last octet of an address is fixed (.10 front proxy, .2x clients)."""

    LOCKS = pathlib.Path(tempfile.gettempdir()) / "kcex-nets"
    _taken: ClassVar[dict[int, "Nets"]] = {}

    def __init__(self, second: int):
        self.second = second

    @classmethod
    def reserve(cls, port: int) -> "Nets":
        if port in cls._taken:
            return cls._taken[port]
        cls.LOCKS.mkdir(exist_ok=True)
        used = subprocess.run(
            [
                "sh",
                "-c",
                "docker network inspect $(docker network ls -q) --format '{{range .IPAM.Config}}{{.Subnet}} {{end}}'",
            ],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.split()
        for n in range(200, 250):
            if any(u.startswith(f"10.{n}.") for u in used):
                continue
            try:
                fd = os.open(cls.LOCKS / str(n), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                continue
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            cls._taken[port] = cls(n)
            return cls._taken[port]
        raise RuntimeError(f"no free 10.200-249 subnet pair (stale locks in {cls.LOCKS}?)")

    @classmethod
    def release(cls, port: int) -> None:
        nets = cls._taken.pop(port, None)
        if nets:
            (cls.LOCKS / str(nets.second)).unlink(missing_ok=True)

    @property
    def front(self) -> str:
        return f"10.{self.second}.0.0/24"

    @property
    def clients(self) -> str:
        return f"10.{self.second}.1.0/24"

    def front_ip(self, last: int) -> str:
        return f"10.{self.second}.0.{last}"

    def client_ip(self, last: int) -> str:
        return f"10.{self.second}.1.{last}"


TRAEFIK = "traefik:v3.8@sha256:e7db1d52872c35deece0a5094549bd49ff8f63f940b88b92b9fc6a48a80c729a"
CADDY = "caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0"
HAPROXY = "haproxy:3.2-alpine@sha256:6e68cf7542cc9e23f052ce6bf95af9d3373685fe1f766caa58a6620188f34099"


def _module(d: pathlib.Path, name: str, compose: str, files: dict[str, str]) -> None:
    (d / "hooks").mkdir(parents=True)
    (d / "module.toml").write_text(
        textwrap.dedent(f'''
        [module]
        name = "{name}"
        description = "CI fixture: {name} in front of the example"

        [provides]
        "fixture.{name}" = "{name}"

        [settings.KEYCONNECT_COMPOSE_PROJECT]
        required = true
        doc = "compose project"

        [settings.KEYCONNECT_PUBLIC_URL]
        required = true
        doc = "public URL"

        [hooks]
        up = "hooks/up"
        down = "hooks/down"
        status = "hooks/status"
        logs = "hooks/logs"
        ''').lstrip()
    )
    for h in ("up", "down", "status", "logs"):
        (d / "hooks" / h).write_text(WRAP)
        (d / "hooks" / h).chmod(0o755)
    (d / "compose.yaml").write_text(textwrap.dedent(compose).lstrip())
    for f, text in files.items():
        (d / f).write_text(text)


def networks(front: str, clients: str, nets: Nets) -> str:
    return f"""
    networks:
      front:
        name: {front}
        ipam: {{config: [{{subnet: "{nets.front}"}}]}}
      clients:
        name: {clients}
        ipam: {{config: [{{subnet: "{nets.clients}"}}]}}
    """


def traefik(d: pathlib.Path, front: str, clients: str, port: int, certs: pathlib.Path, dynamic: str) -> None:
    nets = Nets.reserve(port)
    _module(
        d,
        "front-traefik",
        f"""
    services:
      front:
        image: {TRAEFIK}
        # the entry point as the behind-traefik README asks for: raw paths
        command: ["--entryPoints.websecure.address=:443", "--entryPoints.websecure.http.sanitizePath=false",
                  "--entryPoints.websecure.http.encodedCharacters.allowEncodedSlash=true",
                  "--providers.file.filename=/etc/traefik/keyconnect.yml", "--accessLog=true"]
        ports: ["127.0.0.1:{port}:443"]
        volumes:
          - ./keyconnect.yml:/etc/traefik/keyconnect.yml:ro
          - {certs}:/certs:ro
        networks:
          front: {{ipv4_address: {nets.front_ip(10)}}}
          clients: {{ipv4_address: {nets.client_ip(10)}}}
    """
        + networks(front, clients, nets),
        {"keyconnect.yml": dynamic},
    )


def caddy(d: pathlib.Path, front: str, clients: str, port: int, certs: pathlib.Path, block: str) -> None:
    nets = Nets.reserve(port)
    _module(
        d,
        "front-caddy",
        f"""
    services:
      front:
        image: {CADDY}
        ports: ["127.0.0.1:{port}:443"]
        volumes:
          - ./Caddyfile:/etc/caddy/Caddyfile:ro
          - {certs}:/certs:ro
        networks:
          front: {{ipv4_address: {nets.front_ip(10)}}}
          clients: {{ipv4_address: {nets.client_ip(10)}}}
    """
        + networks(front, clients, nets),
        {"Caddyfile": block},
    )


def haproxy(d: pathlib.Path, front: str, clients: str, port: int, certs: pathlib.Path, cfg: str) -> None:
    nets = Nets.reserve(port)
    _module(
        d,
        "front-haproxy",
        f"""
    services:
      front:
        image: {HAPROXY}
        environment: {{KEYCONNECT_TARGET: "keyconnect-edge:80"}}
        ports: ["127.0.0.1:{port}:443"]
        volumes:
          - ./haproxy.cfg:/usr/local/etc/haproxy/haproxy.cfg:ro
          - {certs}:/certs:ro
        networks:
          front: {{ipv4_address: {nets.front_ip(10)}}}
          clients: {{ipv4_address: {nets.client_ip(10)}}}
    """
        + networks(front, clients, nets),
        {"haproxy.cfg": cfg},
    )


# ---------------------------------------------------------------------------------------------- services
PG = "postgres:18-alpine@sha256:b6972e1115a4ff8eba5d7f7d19184926d1e16d7d1136ae1e1a7ebf286da0f015"
REDIS = "redis:8-alpine@sha256:7958cfbb9d152f87dadfbc89f1b0b15938f0b81ff8982feb327476f4911935c3"


def postgres(d: pathlib.Path, certs: pathlib.Path, init: pathlib.Path) -> None:
    """Your Postgres: TLS on (sslmode=require), the reference roles and databases (init-databases.sh),
    reachable as db.corp.internal."""
    _module(
        d,
        "corp-postgres",
        f"""
    services:
      corp-postgres:
        image: {PG}
        environment:
          POSTGRES_PASSWORD: ${{PG_PASSWORD_ROOT:?}}
          PG_PASSWORD_LITELLM: ${{PG_PASSWORD_LITELLM:?}}
          PG_PASSWORD_KEYCONNECT: ${{PG_PASSWORD_KEYCONNECT:?}}
          PG_PASSWORD_KEYCLOAK: ${{PG_PASSWORD_KEYCLOAK:?}}
          PG_PASSWORD_LITELLM_SPEND_RO: ${{PG_PASSWORD_LITELLM_SPEND_RO:-}}
        entrypoint: ["sh", "-c", "install -o postgres -m 600 /certs/privkey.pem /tmp/key.pem && install -o postgres -m 644 /certs/cert.pem /tmp/cert.pem && exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/tmp/cert.pem -c ssl_key_file=/tmp/key.pem"]
        volumes:
          - {init}:/docker-entrypoint-initdb.d/10-databases.sh:ro
          - {certs}:/certs:ro
        networks:
          default: {{aliases: [db.corp.internal]}}
        healthcheck:
          test: ["CMD-SHELL", "pg_isready -U postgres && psql -U postgres -tAc \\"select 1 from pg_database where datname='keycloak'\\" | grep -q 1"]
          interval: 3s
          retries: 40
    """,
        {},
    )


def redis(d: pathlib.Path) -> None:
    """Your Redis servers: a cache and a ledger (AOF, noeviction), both with a password."""
    _module(
        d,
        "corp-redis",
        f"""
    services:
      corp-cache:
        image: {REDIS}
        command: ["sh", "-c", "exec redis-server --requirepass \\"$$REDIS_CACHE_PASSWORD\\""]
        environment: {{REDIS_CACHE_PASSWORD: "${{REDIS_CACHE_PASSWORD:?}}"}}
        networks: {{default: {{aliases: [cache.corp.internal]}}}}
      corp-ledger:
        image: {REDIS}
        command: ["sh", "-c", "exec redis-server --requirepass \\"$$REDIS_LEDGER_PASSWORD\\" --appendonly yes --maxmemory-policy noeviction"]
        environment: {{REDIS_LEDGER_PASSWORD: "${{REDIS_LEDGER_PASSWORD:?}}"}}
        networks: {{default: {{aliases: [ledger.corp.internal]}}}}
    """,
        {},
    )


def keycloak(d: pathlib.Path, shared: pathlib.Path) -> None:
    """Your Keycloak 26 prepared for KeyConnect (the keyconnect-keycloak image: listener + theme), with its own
    database, reachable as idp.corp.internal."""
    _module(
        d,
        "corp-keycloak",
        f"""
    services:
      corp-idp-db:
        image: {PG}
        environment: {{POSTGRES_USER: keycloak, POSTGRES_PASSWORD: "${{PG_PASSWORD_KEYCLOAK:?}}", POSTGRES_DB: keycloak}}
        healthcheck: {{test: ["CMD-SHELL", "pg_isready -U keycloak"], interval: 3s, retries: 40}}
      corp-idp:
        extends: {{file: {shared}/modules/keycloak/compose.yaml, service: keycloak}}
        environment:
          KC_DB_URL: jdbc:postgresql://corp-idp-db:5432/keycloak
        depends_on: {{corp-idp-db: {{condition: service_healthy}}}}
        networks: {{default: {{aliases: [idp.corp.internal]}}}}
    """,
        {},
    )
    toml = (d / "module.toml").read_text()
    toml = toml.replace(
        "[hooks]",
        """[env]
KC_DB_URL = "jdbc:postgresql://corp-idp-db:5432/keycloak"
KC_DB_USERNAME = "keycloak"
KEYCONNECT_EVENTS_URL = "http://keyconnect-api:8000/internal/keycloak-events"

[hooks]""",
        1,
    )
    # the settings (defaults, required secrets) of the keycloak module this fixture extends
    own = set(re.findall(r"^\[settings\.(\w+)\]", toml, re.M))
    shared_toml = (shared / "modules/keycloak/module.toml").read_text()
    for block in re.findall(r"^\[settings\.\w+\]\n(?:(?!\[).*\n)*", shared_toml, re.M):
        if re.match(r"\[settings\.(\w+)\]", block).group(1) not in own:
            toml += "\n" + block
    (d / "module.toml").write_text(toml)
