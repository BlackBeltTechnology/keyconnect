"""L2: revocation does not wait for LiteLLM's `/key/delete` (production fix, P101 after heavy usage).

After ~300k LiteLLM spend rows `/key/delete` took over 60 s, breaking "revoked within 60 s on every replica".
Revoking now `/key/block`s the key (spike 2.12: reaches every replica at once), answers "Revoked" only after
that, and deletes in the background with retries. Here the spend table holds 300k rows (one bounded INSERT,
about 200 MB, size checked) and the key's LiteLLM row is held `FOR KEY SHARE` for 90 s: that lock lets the
block's UPDATE through but makes the DELETE wait, so `/key/delete` takes > 60 s deterministically.
"""

import json
import pathlib
import shutil
import subprocess
import time

import pytest
from kcstack import COMPOSE, ROOT, wait_until
from test_sync_keys import ROUTE, _member, kc, models_status, platform, rkc, route  # noqa: F401

ROWS = 300_000
LOCK_S = 90
MAX_TABLE_BYTES = 2 * 1024**3


def _sql(query: str, *, check: bool = True) -> str:
    p = subprocess.run(
        [*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "litellm", "-Atc", query],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not check or p.returncode == 0, p.stderr[-2000:]
    return p.stdout.strip()


@pytest.fixture
def big_spend_table():
    """300k spend rows (DISK SAFETY: bounded, host free space and table size checked), removed afterwards."""
    # 20 GB: 10x the table bound below (a CI runner has about 35 GB free)
    assert shutil.disk_usage(pathlib.Path.home()).free > 20 * 1024**3, "under 20 GB free on the host: not run"
    _sql(
        'INSERT INTO "LiteLLM_SpendLogs" (request_id, call_type, api_key, spend, total_tokens, "startTime", '
        '"endTime", model, metadata) '
        "SELECT 'kc-bulk-' || g, 'acompletion', md5((g % 20)::text) || md5('kc'), 0.001, 30, "
        "now() - g * interval '1 second', now() - g * interval '1 second', 'fake-model', '{}'::jsonb "
        f"FROM generate_series(1, {ROWS}) g ON CONFLICT DO NOTHING"
    )
    assert int(_sql("""SELECT pg_total_relation_size('"LiteLLM_SpendLogs"')""")) < MAX_TABLE_BYTES
    assert int(_sql("""SELECT count(*) FROM "LiteLLM_SpendLogs" WHERE request_id LIKE 'kc-bulk-%'""")) == ROWS
    yield
    _sql("""DELETE FROM "LiteLLM_SpendLogs" WHERE request_id LIKE 'kc-bulk-%'""")


def test_revoke_is_401_on_both_replicas_within_60s_while_delete_is_slow(kc, rkc, platform, big_spend_table):  # noqa: F811
    uid = _member(kc, rkc, "ben", platform)
    created = route("create", uid, "laptop")["body"]
    secret, kid = created["secret"], created["id"]
    assert models_status(secret, "a") == 200 and models_status(secret, "b") == 200
    h = _sql(f"""SELECT token FROM "LiteLLM_VerificationToken" WHERE key_alias = 'kc-{kid}'""")
    assert len(h) == 64
    lock = subprocess.Popen(
        [*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "litellm", "-c",
         f"""BEGIN; SELECT 1 FROM "LiteLLM_VerificationToken" WHERE token = '{h}' FOR KEY SHARE; """
         f"SELECT pg_sleep({LOCK_S}); COMMIT;"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    revoke = None
    try:
        assert wait_until(
            lambda: _sql(f"SELECT count(*) FROM pg_stat_activity WHERE query LIKE '%pg_sleep({LOCK_S})%' "
                         "AND state = 'active' AND pid <> pg_backend_pid()") == "1",
            timeout=20,
        )  # fmt: skip
        start = time.monotonic()
        revoke = subprocess.Popen(
            [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", ROUTE, "revoke", uid, kid],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )  # fmt: skip
        assert revoke.stdout is not None
        answered = json.loads(revoke.stdout.readline())  # printed once the route answered
        answered_s = time.monotonic() - start
        assert answered["status"] == 200, answered
        assert answered_s < 30, f"revoke answered after {answered_s:.0f} s"
        assert route("list", uid)["body"] == []  # revoke = delete: no longer listed
        assert wait_until(lambda: models_status(secret, "a") == 401, timeout=60 - (time.monotonic() - start))
        assert wait_until(lambda: models_status(secret, "b") == 401, timeout=60 - (time.monotonic() - start))
        refused_s = time.monotonic() - start
        assert revoke.poll() is None, "the background delete finished while the row was locked"
        # The delete really is slow (> 60 s), and finishes in the background once the lock is gone.
        revoke.wait(timeout=LOCK_S + 120)
        assert revoke.returncode == 0, revoke.stderr.read()[-2000:] if revoke.stderr else ""
        deleted_s = time.monotonic() - start
        assert deleted_s > 60
        assert _sql(f"""SELECT count(*) FROM "LiteLLM_VerificationToken" WHERE token = '{h}'""") == "0"
        print(f"answered {answered_s:.1f} s, 401 on both {refused_s:.1f} s, deleted {deleted_s:.1f} s")
    finally:
        lock.kill()
        _sql(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE query LIKE '%pg_sleep({LOCK_S})%' "
             "AND pid <> pg_backend_pid()", check=False)  # fmt: skip
        if revoke is not None and revoke.poll() is None:
            revoke.kill()
    assert route("list", uid)["body"] == []  # revoke = delete: no longer listed
