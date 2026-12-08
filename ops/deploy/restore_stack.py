"""Throwaway restore stack for restore-check.sh (release-deployment "Operator restore check", 10.5).

  restore_stack.py <exported module configs dir> <out.yaml>

Merges the resolved compose configs `deploy.sh export` wrote (one per module) into one compose file holding only
the data and application services (postgres, redis, redis-kc, keycloak, keyconnect-api, litellm) plus `restore`,
the backup image as a tool service (profile `tool`, used with `compose run`). Ports are dropped, the network is
internal (no egress: a restored copy never refreshes provider tokens or posts alerts), volume names are dropped so
the throwaway project gets fresh volumes, never the deployment's. Standard library only (JSON is YAML).
"""

import json
import sys
from pathlib import Path

KEEP = ("postgres", "redis", "redis-kc", "keycloak", "keyconnect-api", "litellm")
DROP_KEYS = ("ports", "container_name", "networks", "depends_on", "restart")


def main(src: Path, out: Path) -> int:
    services: dict = {}
    volumes: dict = {}
    for f in sorted([*src.glob("*.json"), *src.glob("*.yaml")]):
        data = json.loads(f.read_text()) if f.read_text().lstrip().startswith("{") else _yaml(f)
        services |= data.get("services") or {}
        volumes |= data.get("volumes") or {}
    missing = [s for s in (*KEEP, "backup") if s not in services]
    if missing:
        print(
            f"restore-check: FAIL: the setup has no {', '.join(missing)} service: a restore check needs the bundled "
            "postgres, redis, redis-kc, keycloak, keyconnect-api, litellm and backup modules (with your own Postgres, "
            "restore into it with your tools)",
            file=sys.stderr,
        )
        return 1
    stack = {}
    for name in KEEP:
        svc = {k: v for k, v in services[name].items() if k not in DROP_KEYS}
        # host bind mounts may be production data (an operator's overlay): the throwaway copy only reads them
        svc["volumes"] = [{**v, "read_only": True} if v.get("type") == "bind" else v for v in svc.get("volumes", [])]
        stack[name] = svc
    backup = services["backup"]
    stack["restore"] = {
        "image": backup["image"],
        "environment": backup.get("environment", {}),
        "entrypoint": ["sh"],
        "profiles": ["tool"],
    }
    used = {
        v["source"]
        for s in stack.values()
        for v in s.get("volumes", [])
        if isinstance(v, dict) and v.get("type") == "volume"
    }
    vols = {
        k: {kk: vv for kk, vv in v.items() if kk not in ("name", "external")} for k, v in volumes.items() if k in used
    }
    doc = {"services": stack, "volumes": vols, "networks": {"default": {"internal": True}}}
    out.write_text(json.dumps(doc, indent=1))
    return 0


def _yaml(f: Path) -> dict:
    """`docker compose config --format json` is what export writes; YAML only as a fallback (needs PyYAML)."""
    import yaml

    return yaml.safe_load(f.read_text())


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
