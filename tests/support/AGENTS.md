# tests/support

Helpers shared by every pytest suite (on `pythonpath` in `pyproject.toml`).

| File | Purpose |
|---|---|
| `fake_litellm.py` | `FakeLiteLLM`: in-memory LiteLLM management API (keys, teams, users, deployments, router settings, guardrails; `fail`/`fail_n`). See change: group-admins-and-admin-plugin. |
| `kc_people.py` | `await person(session, uid, home, ask=, admin=, group_admin=, status=)`: seeds membership records (user, memberships, roles) in L1 tests without effects. See change: keyconnect-owns-membership. |
| `kc_test_containers.py` | Ownership of test containers: `labels()` / `owned()` (`com.keyconnect.test=1`, `.run`, `.pid`, `.host`), `start(kind, image, port, ...)` (`docker run -d --rm`, name `kc-test-<kind>-<run id>`), `on_exit(cmd)` (atexit + SIGTERM/SIGHUP + detached reaper that runs `cmd` once the pid is gone), `cleanup(cmd)`, `reap_stale()` (removes labelled containers of this host whose owner pid is gone; concurrent runs are safe), `wait(ready, timeout)`. |
| `test_kc_test_containers.py` | Cleanup runs after exit, SIGTERM, SIGHUP, SIGINT and SIGKILL of the owner (no Docker needed): `uv run pytest tests/support`. |
