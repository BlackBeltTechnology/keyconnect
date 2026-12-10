# server/api/tests/unit/kpi (WP-kpi)

L1 tests for usage KPIs. Postgres and Redis in Docker (skipped without it; real Redis for stream XINFO semantics).

| File | Purpose |
|---|---|
| `conftest.py` | `pg_base_url`/`pg_url`/`sessions` (users ana/ben/cara in platform, olga/dan in data), `redis`, `ev`/`add_rows`, `Clock` (`NOW` = 2027-03-10 14:20 UTC), `api` (ASGI, web principal overridden, `as_`). |
| `test_kpi_consumer.py` | Consumer: sources/giver, crash before ack, dead replica claim, Postgres down, overflow count + alert, bad versions. |
| `test_kpi_purge.py` | 90-day purge (rows and rollup buckets), job lock. |
| `test_kpi_rollup.py` | 0003 rollup trigger (insert once, delete subtracts), rollup reads equal raw reads per tab (7d/30d, group/all), single-value percentile exact (P311). |
| `test_kpi_buckets.py` | Bucket counts, partial edges, placement, unsupported ranges. |
| `test_kpi_api.py` | Scopes (me/group/all, 403, no group), formulas (cost change, TTFT pXX, cache share/hit rate, speed, failover, sticky, used from others), empty results, cooldowns. |
| `test_kpi_people.py` | People lists every member: zero rows, sort, own accounts, last sign-in / `signed_in`, removed/moved/disabled members, admin all, 2,003 members (p95 < 500 ms asserted only with `KC_PERF=1`: CI runners are too noisy). |
| `test_kpi_accounts.py` | Window split, freshness, dollar plan week, value vs fee, scope me vs group, spare under group, room per account. |
| `test_kpi_crosscheck.py` | Cost cross-check: previous day compared, once a day, mismatch logged, skipped (no URL / unreachable) and retried, admin Cost tab field. |
| `test_kpi_pricing.py` | Cost at list price through LiteLLM's cost function over a served-map entry ($6.15, cache read), unknown model at the highest family sibling ($15, estimate) summed by the Cost tab (9.15, 9.16). |
| `test_kpi_insight.py` | AA fetch cadence, map, failures (500/redirect/hang) keep cache + 1 h retry, model-insight route. |
