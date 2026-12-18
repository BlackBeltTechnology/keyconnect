"""`migrate <old .env> <dir>` (design D11): write a single-host setup that reproduces a 0.x install.

Copies `single-host/` and `_shared/` from the examples next to the engine into <dir> (symlinks dereferenced),
translates the old variables into `[settings]`, keeps every other value (the secrets) in the new `.env`, turns
each service of an old `compose.replicas.yaml` that extends `litellm` into a LiteLLM replica module (anything
else in that file is named in a warning), and keeps the compose project name,
so the old volumes (`keyconnect_pgdata`, ...) are reused. Refuses a target that already holds a setup.
"""

import os
import pathlib
import re
import shutil
import sys

from kcdeploy.errors import DeployError
from kcdeploy.resolve import read_env_file

ENGINE = pathlib.Path(__file__).resolve().parent
# repository: ops/deploy/kcdeploy -> docs/deploy/examples; release bundle: deploy/kcdeploy -> docs/deploy/examples
# release bundle: release.env next to deploy.sh names this release (version, registry, signing identity)
RELEASE_ENV = ENGINE.parents[1] / "release.env"
CANDIDATES = (ENGINE.parents[2] / "docs/deploy/examples", ENGINE.parents[1] / "docs/deploy/examples")
# old variables that become settings (or are dropped); every other line of the old .env is kept in the new .env
TRANSLATED = {
    "COMPOSE_FILE",
    "COMPOSE_PROJECT_NAME",
    "KEYCONNECT_DOMAIN",
    "KEYCONNECT_SCHEME",
    "KEYCONNECT_HTTP_PORT",
    "KEYCONNECT_HTTPS_PORT",
    "KEYCONNECT_TLS_LOCAL_CERTS",
    "BACKUP_PATH",
    "KEYCONNECT_CONFIG_DIR",
    "KEYCONNECT_LITELLM_UPSTREAMS",
    "KEYCONNECT_COSIGN_IDENTITY",  # the old release's identity (install.sh wrote it); the new release sets its own
    "KEYCONNECT_COSIGN_KEY",  # moved to setup.toml as an absolute path (relative paths meant the old directory)
}
KEPT_AS_SETTINGS = (
    "KEYCONNECT_VERSION",
    "KEYCONNECT_FIRST_ADMIN_EMAIL",
    "KEYCLOAK_SMTP_HOST",
    "KEYCLOAK_SMTP_PORT",
    "KEYCLOAK_SMTP_FROM",
    "KEYCLOAK_SMTP_USER",
    "KEYCLOAK_SMTP_STARTTLS",
    "KEYCLOAK_SMTP_SSL",
    "KEYCONNECT_REGISTRY",
    "KEYCONNECT_MIN_APP_VERSION",
    "KEYCONNECT_ALERT_WEBHOOK_URL",
    "BACKUP_AT",
    "KEYCONNECT_TRUSTED_PROXIES",
    "KC_BOOTSTRAP_ADMIN_USERNAME",
)


def examples() -> pathlib.Path:
    for c in CANDIDATES:
        if (c / "single-host/setup.toml").is_file():
            return c
    raise DeployError("migrate: the examples (docs/deploy/examples/single-host) are not next to the engine")


def _env_quote(key: str, v: str) -> str:
    """A .env value that reads back exactly (Compose rules: unquoted ` #` starts a comment, outer quotes go)."""
    for q in ("'", '"'):
        if q not in v:
            return f"{q}{v}{q}"
    raise DeployError(f"migrate: {key} holds both ' and \"; a .env value cannot carry it unchanged: change it first")


def _toml(v: str) -> str:
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _public_url(old: dict[str, str], prod: bool) -> str:
    domain = old.get("KEYCONNECT_DOMAIN") or "keyconnect.example.com"
    scheme = old.get("KEYCONNECT_SCHEME") or ("https" if prod or not old.get("KEYCONNECT_HTTP_PORT") else "http")
    port = old.get("KEYCONNECT_HTTPS_PORT" if scheme == "https" else "KEYCONNECT_HTTP_PORT", "")
    default = "443" if scheme == "https" else "80"
    return f"{scheme}://{domain}" + (f":{port}" if port and port != default else "")


def _project(old: dict[str, str], old_dir: pathlib.Path) -> str:
    """The old stack's compose project: COMPOSE_PROJECT_NAME, else the last top-level `name:` among the
    COMPOSE_FILE files (as Docker Compose resolves it), else `keyconnect` (0.x compose.yaml)."""
    if old.get("COMPOSE_PROJECT_NAME"):
        return old["COMPOSE_PROJECT_NAME"]
    name = "keyconnect"
    for f in filter(None, old.get("COMPOSE_FILE", "compose.yaml").split(":")):
        path = old_dir / f
        if path.is_file():
            m = re.search(r"^name:\s*['\"]?([a-z0-9][a-z0-9_-]*)", path.read_text(), re.M)
            if m:
                name = m.group(1)
    return name


def _replicas(old_dir: pathlib.Path) -> tuple[list[str], list[str]]:
    """(replicas, other): services of an old `compose.replicas.yaml` that extend `litellm` (a replica each), and
    everything else in the file (other services, top-level keys), which `migrate` cannot carry over. Standard
    library only: the file's `services:` blocks are read by indentation."""
    f = old_dir / "compose.replicas.yaml"
    if not f.is_file():
        return [], []
    replicas: list[str] = []
    other: list[str] = []
    section, current, body = "", "", []

    def close() -> None:
        if section == "services" and current:
            text = "\n".join(body)
            is_replica = re.search(r"service:\s*['\"]?litellm['\"]?\s*[,}\n]", text + "\n") and "extends" in text
            (replicas if is_replica else other).append(current)

    for line in f.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        top = re.match(r"^([A-Za-z_][\w-]*):", line)
        if top:
            close()
            section, current, body = top.group(1), "", []
            if section != "services":
                other.append(f"{section}:")
            continue
        svc = re.match(r"^  ([a-z0-9][a-z0-9_-]*):\s*(.*)$", line)
        if svc and section == "services":
            close()
            current, body = svc.group(1), [svc.group(2)]
        elif current:
            body.append(line)
    close()
    return replicas, other


def migrate(old_env: pathlib.Path | str, target: pathlib.Path | str) -> pathlib.Path:
    old_env, target = pathlib.Path(old_env).resolve(), pathlib.Path(target).resolve()
    if not old_env.is_file():
        raise DeployError(f"migrate: {old_env} does not exist (the .env of the old install)")
    if target.exists() and any(target.rglob("setup.toml")):
        raise DeployError(f"migrate: {target} already holds a setup (setup.toml); choose an empty directory")
    old = read_env_file(old_env)
    prod = "compose.prod.yaml" in old.get("COMPOSE_FILE", "")
    src = examples()
    settings: dict[str, str] = {
        "KEYCONNECT_PUBLIC_URL": _public_url(old, prod),
        "KEYCONNECT_COMPOSE_PROJECT": _project(old, old_env.parent),
    }
    settings |= {k: old[k] for k in KEPT_AS_SETTINGS if old.get(k)}
    if RELEASE_ENV.is_file():  # migrating with a newer bundle: deploy that release
        release = read_env_file(RELEASE_ENV)
        settings |= {
            k: release[k]
            for k in ("KEYCONNECT_VERSION", "KEYCONNECT_REGISTRY", "KEYCONNECT_COSIGN_IDENTITY")
            if release.get(k)
        }
    if old.get("KEYCONNECT_COSIGN_KEY"):  # a registry mirror's public key, relative to the old install
        key = pathlib.Path(old["KEYCONNECT_COSIGN_KEY"])
        settings["KEYCONNECT_COSIGN_KEY"] = str(key if key.is_absolute() else (old_env.parent / key).resolve())
    overlays = False
    if old.get("KEYCONNECT_TLS_LOCAL_CERTS"):
        settings["KEYCONNECT_TLS"] = "internal"
    if not prod and old.get("KEYCONNECT_HTTP_PORT"):  # the dev stack: plain HTTP on 127.0.0.1:<port>
        settings |= {
            "KEYCONNECT_EDGE_BIND_HTTP": f"127.0.0.1:{old['KEYCONNECT_HTTP_PORT']}",
            "KEYCONNECT_EDGE_BIND_HTTPS": "",
        }
    elif settings.get("KEYCONNECT_TLS") == "internal" and old.get("KEYCONNECT_HTTPS_PORT"):  # local staging
        settings |= {
            "KEYCONNECT_EDGE_BIND_HTTP": "",
            "KEYCONNECT_EDGE_BIND_HTTPS": f"127.0.0.1:{old['KEYCONNECT_HTTPS_PORT']}",
            # verify trusts the edge's internal CA (copied out on up) and connects to the loopback port
            "KEYCONNECT_VERIFY_CA": "root.crt",
            "KEYCONNECT_VERIFY_CONNECT": f"127.0.0.1:{old['KEYCONNECT_HTTPS_PORT']}",
        }
        overlays = True  # no port 80: LiteLLM takes the scheme from the edge (staging's overlay)
    if prod:
        settings["KEYCONNECT_BACKUP_PATH"] = old.get("BACKUP_PATH") or "/var/backups/keyconnect"
        config = pathlib.Path(old.get("KEYCONNECT_CONFIG_DIR") or "./config")
        settings["KEYCONNECT_CONFIG_DIR"] = str(config if config.is_absolute() else (old_env.parent / config).resolve())
    else:
        if old.get("BACKUP_PATH"):
            settings["KEYCONNECT_BACKUP_PATH"] = old["BACKUP_PATH"]
        if old.get("KEYCONNECT_CONFIG_DIR"):
            settings["KEYCONNECT_CONFIG_DIR"] = old["KEYCONNECT_CONFIG_DIR"]
    replicas, other = _replicas(old_env.parent)
    if other:
        print(
            f"migrate: warning: compose.replicas.yaml also holds {', '.join(other)}: not carried over (only LiteLLM "
            "replicas are); add them to the setup yourself (a compose overlay: KEYCONNECT_COMPOSE_OVERLAYS)",
            file=sys.stderr,
        )
    if replicas or old.get("KEYCONNECT_LITELLM_UPSTREAMS"):
        names = ["litellm", *replicas]
        listed = old.get("KEYCONNECT_LITELLM_UPSTREAMS", "").split() or [f"{n}:4000" for n in names]
        settings["KEYCONNECT_LITELLM_UPSTREAMS"] = " ".join(u if "://" in u else f"http://{u}" for u in listed)

    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src / "_shared", target / "_shared", symlinks=False, dirs_exist_ok=True)
    shutil.copytree(src / "single-host", target / "single-host", symlinks=False)
    if overlays:
        shutil.copytree(src / "staging/overlays", target / "single-host/overlays", symlinks=False)
        settings["KEYCONNECT_COMPOSE_OVERLAYS"] = "overlays"
    setup = target / "single-host/setup.toml"
    text = setup.read_text()
    head, _, _ = text.partition("\n[settings]\n")
    lines = "".join(f"{k} = {_toml(v)}\n" for k, v in settings.items())
    for name in replicas:  # one module per old replica service, from the litellm-replicas example
        mod = target / "single-host/modules" / name
        shutil.copytree(src / "litellm-replicas/modules/litellm-2", mod, symlinks=False)
        for f in (mod / "module.toml", mod / "compose.yaml"):
            f.write_text(f.read_text().replace("litellm-2", name))
    litellm = '  "../_shared/modules/litellm",\n'
    head = head.replace(litellm, litellm + "".join(f'  "modules/{n}",\n' for n in replicas), 1)
    note = f"# migrated from {old_env} (deploy.sh migrate); the secrets stayed in .env\n"
    setup.write_text(head + "\n[settings]\n" + note + lines)
    env = target / "single-host/.env"
    kept = [f"{k}={_env_quote(k, v)}\n" for k, v in old.items() if k not in TRANSLATED and k not in KEPT_AS_SETTINGS]
    if not old.get("LITELLM_SALT_KEY") and old.get("LITELLM_MASTER_KEY"):
        # LiteLLM encrypted the stored deployments with its master key (its fallback without a salt key): the salt
        # key must stay that value, or the stored models can no longer be read (group-admins-and-admin-plugin)
        kept.append(f"LITELLM_SALT_KEY={_env_quote('LITELLM_SALT_KEY', old['LITELLM_MASTER_KEY'])}\n")
    # created owner-only (never briefly readable), then filled
    fd = os.open(env, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"# secrets from {old_env} (deploy.sh migrate)\n" + "".join(kept))
    env.chmod(0o600)
    return setup
