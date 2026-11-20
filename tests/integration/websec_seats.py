"""L3 setup for `tests/e2e/websec.spec.ts` (5.60 F104, 5.61 F105): clears every `keyconnect-admin`, then grants
`n` new admins in order (one sync each, so grant times order the seats). Prints the last admin's
`{"username", "password"}` as JSON: with n=6 the 6th admin by grant time (no LiteLLM seat), with n=1 a seated one.

    uv run python tests/integration/websec_seats.py 6
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "support"))  # kc_test_containers (pytest's pythonpath)

from kcfixtures import _env
from test_sync_admin import _clear_admins
from test_sync_events import admin_client, full_sync
from test_websec_gate import make_user
from test_websec_litellm_sso import drop_default_user


def main(n: int) -> None:
    stack = _env()
    kc = admin_client(stack)
    drop_default_user(stack)  # LiteLLM's master-key identity row would hold a seat
    _clear_admins(kc)
    full_sync()
    for _ in range(n):
        _uid, name, password = make_user(kc, admin=True)
        full_sync()
    print(json.dumps({"username": name, "password": password}))


if __name__ == "__main__":
    main(int(sys.argv[1]))
