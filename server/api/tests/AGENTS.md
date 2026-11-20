# server/api/tests

L1 tests of keyconnect-api: `uv run pytest server` (api + plugin together). Directory `unit/<area>/conftest.py` holds
the area's fakes; NO conftest or test module starts a container itself.

Docker (Postgres + Redis): the whole `server` session uses ONE Postgres and ONE Redis container, from
`server/conftest.py` (helper `tests/support/kc_test_containers.py`), started lazily by the first test that needs
them, skipped without Docker. Labelled `com.keyconnect.test=1`, named `kc-test-{pg,redis}-<run id>`, `--rm`; removed
at session end, on Ctrl-C/SIGTERM/SIGHUP and by a reaper if the run is killed; a new run first removes containers
of dead runs. Check: `ops/test-containers.sh` (2 during a run, 0 after).

| Fixture (server/conftest.py) | Use |
|---|---|
| `pg_url` | A fresh database per test, schema at head (cloned from the `kc_head` template, migrated once). |
| `pg_db(head=False)` | Factory: a new empty database (migration tests) or a head clone; override `pg_url` with it. |
| `pg_base_url` | Admin URL (database `postgres`): create your own databases, never store data in it. |
| `redis_url` | Real Redis, one DB index per test area (test file's directory); flush it in your fixture. |
