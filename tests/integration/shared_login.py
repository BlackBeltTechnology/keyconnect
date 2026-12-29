"""The fake Claude behind tests/e2e/plugin.spec.ts "a shared sign-in" (accounts overlay). Prints one line.

point              the Claude definition signs in at the fake provider; "skip" when the overlay is not up
approve <url>      the person signs in there: the address of the last page
end <account id>   the provider ends the sign-in (the next token refresh is refused)
gone <account id>  removes the shared account
"""

import subprocess
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parents[1] / "support"))  # kc_test_containers (pytest's pythonpath)
from kcstack import ROOT
from test_accounts_logins import COMPOSE_A, FAKE_OAUTH, POINT_AT_FAKE, _approve, _py
from test_accounts_refresh import _refresh, _state
from test_shared_providers import GONE

cmd, args = sys.argv[1], sys.argv[2:]
port = subprocess.run([*COMPOSE_A, "port", "fake-oauth", "9443"], check=False, cwd=ROOT, capture_output=True, text=True)
if port.returncode or not port.stdout.strip():
    sys.exit(print("skip"))
with httpx.Client(base_url=f"https://{port.stdout.split()[0]}", verify=False, timeout=30) as fo:
    if cmd == "point":
        print(_py(POINT_AT_FAKE, FAKE_OAUTH, "claude").strip() or "ok")
    elif cmd == "approve":
        print(_approve(fo, args[0], "company-1"))
    elif cmd == "end":
        fo.post("/_control/script", json={"kind": "refresh", "answers": [[400, {"error": "invalid_grant"}]]})
        _refresh(args[0])
        print(_state(args[0])["status"])
    elif cmd == "gone":
        print(_py(GONE, args[0], "root").strip())
