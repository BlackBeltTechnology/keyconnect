"""L2 master key confinement: its value is only in the litellm replicas' and keyconnect-api's environment, never
in another container, an image layer or the build arguments.

Task 5.73 (X131).
"""

import json
import subprocess

from kcstack import COMPOSE, ROOT

ALLOWED = {"litellm", "litellm-b", "keyconnect-api", "api-b", "api-c"}  # api-b/api-c: keyconnect-api replicas


def run(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=True, cwd=ROOT).stdout


def test_master_key_only_where_needed(master_key):
    holders = set()
    for cid in run(*COMPOSE, "ps", "-q").split():
        info = json.loads(run("docker", "inspect", cid))[0]
        service = info["Config"]["Labels"].get("com.docker.compose.service", "?")
        if any(master_key in e for e in info["Config"].get("Env") or []):
            holders.add(service)
        assert master_key not in json.dumps(info["Config"].get("Cmd") or []), service
        image = info["Config"]["Image"]
        history = run("docker", "history", "--no-trunc", "--format", "{{.CreatedBy}}", image)
        assert master_key not in history, f"master key in the layers of {image}"
        assert master_key not in json.dumps(json.loads(run("docker", "image", "inspect", image))[0]["Config"]), image
    assert holders == ALLOWED & holders and {"litellm", "keyconnect-api"} <= holders, holders
    config = json.loads(run(*COMPOSE, "config", "--format", "json"))
    for name, svc in config["services"].items():
        args = (svc.get("build") or {}).get("args") or {}
        assert master_key not in json.dumps(args), name
