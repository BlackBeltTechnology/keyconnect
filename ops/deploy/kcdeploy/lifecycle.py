"""Lifecycle commands over a plan (design D9; group 4): up, upgrade, down, status, backup.

up      = preflight (published ports free unless the module already runs, then every `preflight` hook; the first
          failure stops everything) -> `up` hooks in start order -> wait until every `status` hook is healthy ->
          verify the edge contract (the caller's `verify`, which stops the edge on failure).
upgrade = cosign-verify every `signed_images` entry -> every `backup` hook (no backup module: only with
          allow_no_backup) -> as up. Any failure before the first `up` hook changes nothing.
"""

import datetime
import hashlib
import json
import os
import pathlib
import re
import shutil
import socket
import subprocess
import time
from collections.abc import Callable

from kcdeploy import hooks, resolve
from kcdeploy.errors import DeployError
from kcdeploy.resolve import TEMPLATE, Plan, Resolved, render

Verify = Callable[[Plan], None]
COSIGN_IMAGE = "ghcr.io/sigstore/cosign/cosign:v2.5.3"
COSIGN_ISSUER = "https://token.actions.githubusercontent.com"
DEFAULT_IDENTITY = r"^https://github\.com/keyconnect/keyconnect/\.github/workflows/release\.yml@refs/tags/v"


def say(text: str) -> None:
    print(f"deploy: {text}", flush=True)


def _detail(plan: Plan, res: subprocess.CompletedProcess[str]) -> str:
    return plan.mask((res.stderr or res.stdout or "").strip()) or f"exit {res.returncode}"


# ---- status and logs


def status_of(plan: Plan, r: Resolved) -> tuple[bool, str]:
    if not hooks.has(r, "status"):
        return True, "no status hook"
    res = hooks.run(plan, r, "status", capture=True, timeout=60)
    if res.returncode != 0:
        return False, f"status hook exit {res.returncode}"
    out = res.stdout.strip()
    try:
        data = json.loads(out)
    except ValueError:
        return False, plan.mask(f"status hook printed no JSON: {out[:200]}")
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("healthy"), bool)
        or not isinstance(data.get("detail", ""), str)
    ):
        return False, "status hook printed invalid JSON fields"
    return data["healthy"], plan.mask(data.get("detail", ""))


def logs_since(plan: Plan, r: Resolved, since: str) -> str:
    res = hooks.run(plan, r, "logs", args=(since,), capture=True, timeout=120)
    if res.returncode != 0:
        raise DeployError(f"module {r.module.name}: logs hook failed: {_detail(plan, res)}")
    return res.stdout


_ERROR = re.compile(r"\b(error|exception|critical|fatal|panic)\b|Error\b", re.I)


def last_error(plan: Plan, r: Resolved) -> str:
    """The module's last error lines from its `logs` hook (10 minutes back), so nobody has to look for them."""
    since = datetime.datetime.now(datetime.UTC) - datetime.timedelta(minutes=10)
    try:
        lines = [x for x in logs_since(plan, r, since.strftime("%Y-%m-%dT%H:%M:%SZ")).splitlines() if x.strip()]
    except DeployError:
        return ""
    at = max((i for i, x in enumerate(lines) if _ERROR.search(x)), default=len(lines) - 1)
    shown = [f"  {x[:500]}" for x in lines[max(at - 2, 0) : at + 6]]
    return plan.mask("\n".join([f"\nlast log lines of {r.module.name}:", *shown])) if shown else ""


def status(plan: Plan) -> list[tuple[str, bool, str]]:
    return [(r.module.name, *status_of(plan, r)) for r in plan.modules]


# ---- preflight


def _listening(address: str) -> bool:
    """`[host:]port`; a bare port (every address, IPv6 too) is probed on loopback."""
    host, _, port = address.rpartition(":")
    host = host.strip("[]") or "127.0.0.1"
    if host in ("0.0.0.0", "::", "*"):
        host = "127.0.0.1"
    try:
        with socket.create_connection((host, int(port)), timeout=0.5):
            return True
    except (OSError, ValueError):
        return False


def preflight(plan: Plan) -> None:
    _offline_set(plan)  # an offline set that does not verify stops here, before anything changes
    for r in plan.modules:
        taken = [a for a in r.publishes if _listening(a)]
        if taken and not (hooks.has(r, "status") and status_of(plan, r)[0]):  # its own port when it runs
            raw = [p for p in r.module.publishes if render(p, plan.settings, plan.slots, "") == taken[0]]
            names = [m.group(2) for p in raw[:1] for m in TEMPLATE.finditer(p) if m.group(2)]
            hint = f"; change {', '.join(names)}" if names else ""
            raise DeployError(f"module {r.module.name}: {taken[0]} is already in use by another process{hint}")
        res = hooks.run(plan, r, "preflight", capture=True)
        if res.returncode != 0:
            raise DeployError(f"module {r.module.name}: preflight failed: {_detail(plan, res)}")


# ---- offline image set (KEYCONNECT_OFFLINE_IMAGES)


def _offline_set(plan: Plan) -> pathlib.Path | None:
    name = plan.settings.get("KEYCONNECT_OFFLINE_IMAGES", "")
    if not name:
        return None
    path = plan.setup_file.parent / name
    if not path.is_file():
        raise DeployError(f"KEYCONNECT_OFFLINE_IMAGES: {path} does not exist")
    sums = path.parent / "SHA256SUMS"
    if not sums.is_file():
        raise DeployError(f"KEYCONNECT_OFFLINE_IMAGES: no SHA256SUMS next to {path.name}; nothing loaded")
    listed = [ln.split()[0] for ln in sums.read_text().splitlines() if ln.split()[1:] == [path.name]]
    if not listed:
        raise DeployError(f"KEYCONNECT_OFFLINE_IMAGES: {path.name} is not listed in SHA256SUMS; nothing loaded")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != listed[0]:
        raise DeployError(f"KEYCONNECT_OFFLINE_IMAGES: {path.name} does not match SHA256SUMS; nothing loaded")
    return path


def _docker_load(path: pathlib.Path) -> None:
    """`docker load` reads the gzip-compressed set (`docker save | gzip`) itself."""
    say(f"loading the offline image set {path}")
    with path.open("rb") as f:
        res = subprocess.run(["docker", "load", "-q"], stdin=f, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise DeployError(f"docker load of the offline image set failed: {res.stderr.strip()[:300]}")


def load_offline_images(plan: Plan) -> None:
    """Checks the set against SHA256SUMS, loads it, and tells the modules to pull nothing (KEYCONNECT_OFFLINE=1).
    Once per run: `upgrade` loads it before the signature check and backup, `up` then skips it."""
    if plan.settings.get("KEYCONNECT_OFFLINE") == "1":
        return
    path = _offline_set(plan)
    if path is None:
        return
    _docker_load(path)
    plan.settings["KEYCONNECT_OFFLINE"] = "1"


def check_offline_set(plan: Plan) -> None:
    """`check`: the set exists, is listed in SHA256SUMS and matches it (nothing loaded)."""
    _offline_set(plan)


# ---- up, health, down, backup


def start(plan: Plan) -> None:
    for r in plan.modules:
        if not hooks.has(r, "up"):
            continue
        say(f"starting {r.module.name}")
        res = hooks.run(plan, r, "up")
        if res.returncode != 0:
            raise DeployError(f"module {r.module.name}: up failed (exit {res.returncode}){last_error(plan, r)}")


def wait_healthy(plan: Plan, timeout: float, interval: float) -> None:
    deadline = time.monotonic() + timeout
    while True:
        bad = [(r, d) for r in plan.modules for ok, d in [status_of(plan, r)] if not ok]
        if not bad:
            return
        if time.monotonic() >= deadline:
            names = "; ".join(f"{r.module.name}: {d}" for r, d in bad)
            raise DeployError(f"not healthy in time: {names}" + "".join(last_error(plan, r) for r, _ in bad))
        time.sleep(interval)


def _timeout(plan: Plan) -> float:
    return float(plan.settings.get("KEYCONNECT_DEPLOY_HEALTH_TIMEOUT", "600"))


def up(
    plan: Plan, verify: Verify, interval: float = 2.0, timeout: float | None = None, signatures_checked: bool = False
) -> None:
    # the set and the signatures first: preflight hooks may already run images (keycloak-external runs the api
    # image with the Keycloak admin password), so nothing runs before the images are verified
    load_offline_images(plan)
    if not signatures_checked:
        verify_signatures(plan)  # every signed image, before anything starts (a first install too)
    preflight(plan)
    start(plan)
    wait_healthy(plan, _timeout(plan) if timeout is None else timeout, interval)
    verify(plan)


def down(plan: Plan, only: Callable[[Resolved], bool] | None = None) -> None:
    for r in reversed(plan.modules):
        if only and not only(r):
            continue
        res = hooks.run(plan, r, "down")
        if res.returncode != 0:
            raise DeployError(f"module {r.module.name}: down failed (exit {res.returncode})")


def backup(plan: Plan) -> int:
    n = 0
    for r in plan.modules:
        if not hooks.has(r, "backup"):
            continue
        say(f"backup: {r.module.name}")
        res = hooks.run(plan, r, "backup")
        if res.returncode != 0:
            raise DeployError(f"module {r.module.name}: backup failed (exit {res.returncode}); nothing was changed")
        n += 1
    return n


# ---- upgrade


def _cosign(plan: Plan) -> list[str]:
    configured = plan.settings.get("KEYCONNECT_COSIGN") or os.environ.get("KEYCONNECT_COSIGN")
    if configured:
        return [configured]
    if shutil.which("cosign"):
        return ["cosign"]
    return ["docker", "run", "--rm", COSIGN_IMAGE]


def _image_present(image: str) -> bool:
    res = subprocess.run(["docker", "image", "inspect", "--format", "x", image], capture_output=True, check=False)
    return res.returncode == 0


def _local_hint(image: str) -> str:
    first = image.split("/", 1)[0]
    if "/" in image and resolve.is_local_name(first):
        return f"; if it is your own local build, set KEYCONNECT_LOCAL_IMAGES={first} (docs/deploy.md, Local builds)"
    return ""


def verify_signatures(plan: Plan) -> None:
    images = list(dict.fromkeys(i for r in plan.modules for i in r.signed_images))
    if not images:
        return
    if plan.settings.get("KEYCONNECT_OFFLINE") == "1":  # loaded set: its SHA256SUMS (GPG-signed release) was checked
        say("offline image set: signatures not checked against a registry (SHA256SUMS of the set verified)")
        return
    prefix = plan.settings.get("KEYCONNECT_LOCAL_IMAGES", "")
    local = [i for i in images if prefix and i.startswith(prefix + "/")]
    for image in local:  # a local name not built here would be pulled from docker.io/<prefix>/...
        if not _image_present(image):
            raise DeployError(
                f"local image {image} is not on this machine; Docker would pull it from Docker Hub "
                f"(docker.io/{image}); build it first. Nothing was changed"
            )
        say(f"local build (KEYCONNECT_LOCAL_IMAGES): {image} is not signature-checked")
    images = [i for i in images if i not in local]
    if not images:
        return
    identity = (
        plan.settings.get("KEYCONNECT_COSIGN_IDENTITY")
        or os.environ.get("KEYCONNECT_COSIGN_IDENTITY")
        or DEFAULT_IDENTITY
    )
    cosign = _cosign(plan)
    key = plan.settings.get("KEYCONNECT_COSIGN_KEY") or os.environ.get("KEYCONNECT_COSIGN_KEY", "")
    if key:  # a public key (e.g. a registry mirror that re-signs) instead of the release workflow's identity
        path = str(plan.setup_file.parent / key)
        if cosign[:2] == ["docker", "run"]:  # the cosign container sees the key file at the same path
            cosign = [*cosign[:-1], "-v", f"{path}:{path}:ro", cosign[-1]]
        how = ["--key", path]
    else:
        how = ["--certificate-identity-regexp", identity, "--certificate-oidc-issuer", COSIGN_ISSUER]
    for image in images:
        say(f"verifying signature of {image}")
        argv = [*cosign, "verify", *how, image]
        res = subprocess.run(argv, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            raise DeployError(
                f"signature of {image} does not verify; nothing was changed ({_detail(plan, res)[:300]})"
                + _local_hint(image)
            )


def upgrade(
    plan: Plan, verify: Verify, interval: float = 2.0, timeout: float | None = None, allow_no_backup: bool = False
) -> None:
    # offline: the set (checked against SHA256SUMS) replaces the registry, so it is loaded before the signature
    # check, which then asks no registry; a damaged set stops here, before the backup
    load_offline_images(plan)
    verify_signatures(plan)  # before the backup: an unsigned release changes nothing, not even a dump
    if not any(hooks.has(r, "backup") for r in plan.modules) and not allow_no_backup:
        raise DeployError("no module has a backup hook: confirm an upgrade without backup with --no-backup")
    backup(plan)
    up(plan, verify, interval, timeout, signatures_checked=True)


def now_rfc3339() -> str:
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
