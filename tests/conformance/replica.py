"""Throwaway extra gateway replica: the slot's LiteLLM container cloned (same image id, env, mounts, network, plugin
on, same database and redis) with env overrides and extra read-only files. `docker run --rm`, no volumes; `stop()`
removes it. Used for a DEBUG-log replica (4.16) and a replica that missed a model map reload (4.27)."""

import json
import os
import socket
import subprocess
import uuid

import httpx
import kc_test_containers as kct

PROJECT = os.environ.get("COMPOSE_PROJECT_NAME", "keyconnect")
SOURCE = f"{PROJECT}-litellm-1"
LITELLM_PKG = "/app/.venv/lib/python3.13/site-packages/litellm"


class Replica:
    def __init__(self, env: dict[str, str] | None = None, files: dict[str, str] | None = None):
        """`env` overrides the source's environment; `files` maps a host path to a container path (read-only)."""
        info = json.loads(subprocess.run(["docker", "inspect", SOURCE], capture_output=True, check=True).stdout)[0]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.name = f"kc-replica-{kct.RUN_ID}-{uuid.uuid4().hex[:6]}"
        self.url = f"http://127.0.0.1:{port}"
        merged = dict(e.split("=", 1) for e in info["Config"]["Env"]) | (env or {})
        run = ["docker", "run", "--rm", "-d", "--name", self.name, *kct.owned(), "--network", f"{PROJECT}_default"]
        run += ["-p", f"127.0.0.1:{port}:4000"]
        for k, v in merged.items():
            run += ["-e", f"{k}={v}"]
        for b in info["HostConfig"]["Binds"] or []:
            run += ["-v", b]
        for host, container in (files or {}).items():
            run += ["-v", f"{host}:{container}:ro"]
        run += [info["Image"], *info["Config"]["Cmd"]]
        subprocess.run(run, check=True, capture_output=True, timeout=120)

    def ready(self) -> bool:
        try:
            return httpx.get(f"{self.url}/health/readiness", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def logs(self, since: float) -> str:
        out = subprocess.run(
            ["docker", "logs", "--since", str(int(since) - 1), self.name], capture_output=True, text=True, check=False
        )
        return out.stdout + out.stderr

    def stop(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True, check=False, timeout=60)
