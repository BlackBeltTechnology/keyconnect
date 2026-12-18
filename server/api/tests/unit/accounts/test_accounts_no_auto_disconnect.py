"""never-sign-users-out (subscription-accounts "No automatic disconnect"): only the owner and group-admin routes reach
`disconnect`; nothing sets an account "removed" any more; credentials are deleted only by a disconnect and by the
owner's own reconnect of a legacy removed account; no migration deletes accounts or changes their status."""

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src/keyconnect_api"
MIGRATIONS = SRC / "db/migrations/versions"


def _code(path: Path) -> str:
    return path.read_text()


def _files() -> list[Path]:
    return [p for p in SRC.rglob("*.py") if MIGRATIONS not in p.parents]


def test_disconnect_is_reached_only_from_owner_and_group_admin_routes():
    callers = {
        str(p.relative_to(SRC))
        for p in _files()
        if re.search(r"\bdisconnect(?:_mod)?\.disconnect\(", _code(p))
    }
    assert callers == {"routes/app/accounts.py", "accounts/groupaccounts.py"}


def test_no_code_marks_an_account_removed():
    setters = [
        str(p.relative_to(SRC))
        for p in _files()
        if re.search(r"""\.status\s*(?:,[^=\n]*)?(?<![=!<>])=(?!=)\s*["']removed["']""", _code(p))
    ]
    assert setters == []


def test_credentials_are_deleted_only_by_disconnect_or_an_owner_reconnect():
    deleters = set()
    for p in _files():
        code = _code(p)
        if re.search(r"session\.delete\(\s*cred", code) or re.search(r"delete\(\s*AccountCredential\b", code):
            deleters.add(str(p.relative_to(SRC)))
    assert deleters <= {"accounts/disconnect.py", "accounts/logins.py"}, deleters


def test_no_migration_deletes_accounts_or_changes_their_status():
    for p in MIGRATIONS.glob("*.py"):
        sql = _code(p).lower()
        assert not re.search(r"delete\s+from\s+(accounts|account_credentials)\b", sql), p.name
        assert not re.search(r"update\s+accounts\s+set\s+[^;]*\bstatus\b", sql), p.name
