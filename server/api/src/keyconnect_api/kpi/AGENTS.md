# kpi (WP-kpi)

Usage KPIs (spec usage-kpis, design D9/D10): `request_events` from the redis-kc request stream, the per-user KPI
API behind `routes/kpi.py`, model insight from Artificial Analysis, 90-day retention.

| File | Purpose |
|---|---|
| `__init__.py` | Package marker. |
| `consumer.py` | `Consumer`: `kc:stream:requests` -> `request_events` (idempotent insert then XACK; own pending, XAUTOCLAIM of dead replicas, `GAP_LUA` overflow count into `kc:stream:requests:dropped` + `request_events_dropped` alert). Writes `api_keys.last_used_at` from the event's `key_hash`, at most once per key and minute. |
| `buckets.py` | `RANGES`, `window(range, now)` -> `Window` (UTC-aligned half-open buckets, partial edges), `iso`. |
| `queries.py` | `Scope`, tab computations `overview`/`cost`/`performance`/`reliability`/`people` (every current member of the scope via `_members`, zero rows, last sign-in from web sessions/devices, sort cost, requests, name)/`accounts`, `cooldowns`, `rooms`, `usable_models`; `RETRY_ENABLED`; `source` (raw rows, or for 7d/30d group/all reads over `ROLLUP_MIN_ROWS` the rollups + raw edge buckets in temp tables; nearest-rank histogram percentiles); series cover every bucket of the range (`_points`), latency/TTFT points carry p50 `v` + `p95` (null where empty), `sticky_over_time` (rate, null without pinned turns). `Scope.models`/`.people` narrow every tab; `filters`: their choices. People + percentiles over many requests = one histogram from the raw rows (the rolled-up histograms hold no person). `usage`: Usage page, period before, hourly requests. See change: group-admins-and-admin-plugin (D36). `usage.sources`: own/gift/spare always, every other source present; adds up to totals. |
| `ledger.py` | Ledger reads: window views and `split` (owner/gifts/group/outside), rolling spend, `room`/`rooms` per account via `keyconnect_plugin.state.load` + `quota`. |
| `crosscheck.py` | Daily cost cross-check: previous UTC day `SUM(spend)` of `LiteLLM_SpendLogs` (read-only role) vs `request_events` list cost; stored in `settings` `kpi.cost_cross_check`, "skipped" + logged when unreachable. |
| `insight.py` | Artificial Analysis: `run_once` (due 24 h / retry 1 h, outbound guard), `normalise`, `build_map` (config `modelInsight.map`), `view`. No config file: `load_map` None, stored map kept. |
| `purge.py` | `purge(sessions, now)`: delete rows older than 90 days (trigger subtracts them from the rollups) and rollup buckets before the cutoff. |
| `service.py` | Lifespan `start`/`stop` (consumer, hourly purge, 5-min insight check, hourly cost cross-check, job locks), `sessions()`, `redis()`, `request_now()`, test hooks `set_sessions`/`set_test_deps`. |
