"""Offline installs (compose-hook, KEYCONNECT_OFFLINE=1): reads a module's resolved compose configuration (JSON) on
stdin and prints a compose override that runs every digest-pinned image by its tag (`name:tag@sha256:...` ->
`name:tag`, what `docker load` of the offline set provides) with `pull_policy: never`. Standard library only."""

import json
import sys

services = json.load(sys.stdin).get("services", {})
out = {
    name: {"image": svc["image"].split("@", 1)[0], "pull_policy": "never"}
    for name, svc in services.items()
    if "@sha256:" in svc.get("image", "")
}
print(json.dumps({"services": out} if out else {}))
