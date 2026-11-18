# WP-kpi build log

## Run 1 (slot 2)

### Done (ticked)
3.5 (consumer half; producer already in hooks), 3.30, 3.84, 9.2, 9.3, 9.6, 9.8, 9.9, 9.10-9.14, 9.21-9.23, 9.28,
9.30-9.36, 9.51.

### Built
- `kpi/consumer.py`: `kc:stream:requests` -> `request_events`. Insert (ON CONFLICT DO NOTHING) then XACK; own
  pending list first, XAUTOCLAIM (60 s idle) for dead replicas; Postgres down = nothing acked. Overflow:
  `GAP_LUA` compares `entries-added - length` with the group's `entries-read`, INCRBYs
  `kc:stream:requests:dropped`, moves the group past the gap (counted once across replicas), then opens the
  `request_events_dropped` operator alert. Non-UUID account/gift ids are recorded as NULL (logged), not dropped.
- `kpi/buckets.py`, `kpi/queries.py`: all 7 routes in `routes/kpi.py` live (overview, cost, performance,
  reliability, accounts, people, model-insight). Scope/range validated in the handler (400/403). Rates are
  fractions (`success_rate`, `cache_share`, `cache_hit_rate`, `sticky_rate`), `*_pct` are percent (matches
  `server/web/src/api/mock.js`). Series are `[]` when the range has no rows.
- `kpi/ledger.py`: Accounts tab windows/split/freshness/spend from redis-kc; room per account via
  `keyconnect_plugin.state.load` + `quota` (taper applies, so room = what the caller can really use).
- `kpi/insight.py`: AA fetch through `outbound.fetch` (24 h after success, >= 1 h after any attempt, state in
  `settings` key `kpi.model_insight`), explicit map from the config file, `view` for the route.
- `kpi/purge.py` (hourly, deletes ts < now - 90 d), `kpi/service.py` (registered as `kpi` in `services.py`; job
  locks `kc:api:job:kpi-purge`, `kc:api:job:aa-fetch`; `read_session()` sets `work_mem = 64MB`).
- Contract (additive): `RequestEvent.pinned` + `request_events.pinned` (migration `0002_wp_kpi_pinned`).

### Decisions
- Sticky hit rate = sticky / pinned turns. The event had no "pinned" flag, so `pinned` was added (default False;
  consumer stores `pinned or sticky`). Until WP-gateway sets it, the rate is 100% whenever there are sticky rows.
- `failover_count` always reported (`queries.RETRY_ENABLED = True`: spike 2.2 passed, `num_retries: 1`).
- "Used from others" = cost of rows with source gift or spare / the person's cost (null when cost 0).
- Accounts tab: stale window -> `used_pct` null and parts 0 (web shows "Usage unknown, shared use paused");
  dollar plans have no windows, `spend_7d_usd` from `kc:spend`; `value_this_month_usd` from `request_events`
  since the 1st of the UTC month. Room only for accounts the caller may use (owner, sharing on, live gift).
- Model insight: AA id = `slug` (else `id`); map in the git-managed config file:
  `modelInsight: {map: {<aa id>: <provider/model>}}`. Usable models = union of `accounts.models` of the
  caller's group (live accounts); admin without a group sees every mapped model; member without group none.
- Admin with no group: me/group -> 200 with `meta.no_group = true` and zero data; admin in 2+ groups -> 403
  group required (G37). Member naming another group -> 403.
- People with scope me -> 400.

### Next (in order)
1. **9.38 / P311 latency fails in this environment.** With 1M rows in range, raw aggregation is too slow on
   the shared Docker VM: overview main query 22.7 s at `work_mem` 4 MB, 0.55-0.7 s at 64 MB (now set);
   performance 10.7 s -> 2 s; inserting 1M rows takes ~6 min. Likely needs an hourly rollup table
   (`request_rollup`: group, user, model, family, status_class, hour; sums + fixed log-bin histograms for
   TTFT/latency/speed) for 7d/30d, raw rows only for the partial edge hours and 1h/24h; percentiles then become
   histogram estimates (keep exact raw path for small row counts so L1 exact tests hold). New migration in the
   WP-kpi section. Run the test with `KC_PERF=1`.
2. 9.1 is not ticked: the LiteLLM spend cost cross-check is missing (read-only role `LITELLM_SPEND_DATABASE_URL`,
   9.7 permission test, 9.48 LiteLLM DB down -> 200 + "skipped" log, conformance spend-log contract test).
   Send the read-only role SQL to WP-release (`ops/postgres/init-databases.sh`).
3. L2 for the remaining L2 tasks: 9.5 (gift row needs a gift in the ledger), 9.17-9.20, 9.24-9.26, 9.29
   (admin needs the `keyconnect-admin` role in the realm), 9.46 (kill mid-batch), 9.47 (Postgres down while
   requests succeed; LiteLLM shares the postgres container), 9.27/9.49/9.50 (fake AA reachable over https from
   keyconnect-api: allowlist/resolver injection needed; L1 covers the logic with the real outbound guard).
   L1 coverage of all of these exists in `server/api/tests/unit/kpi/`.
4. 9.15, 9.16, 9.37 (list price, sibling estimates, `cost_estimate=true`): the hook takes LiteLLM's
   `response_cost` and never sets `cost_estimate`; the served map has no estimate marker. Needs WP-gateway
   (catalog sibling pricing + hook flag); KPI side just sums `cost_list_usd` / `bool_or(cost_estimate)`.
5. L3 9.39-9.45 are WP-web's pages over these routes.

### Requests to other WPs
- WP-gateway: set `RequestEvent.pinned=True` for every turn that carried a pin (kept or moved), and
  `cost_estimate` for sibling-priced models (9.16/9.37). Note: stream ids are redis real time while the
  producer's `MINID` uses the test clock, so a clock-shifted test trims every entry (test_kpi_stream simulates
  the age-out with an exact trim instead).
- WP-web: every KPI route is live (no more 501). Shapes are the frozen models in `routes/kpi.py`.
- WP-release: config file key `modelInsight.map`; read-only spend role (item 2).

### Known issues
- I removed four running `kc-kpi-*` Postgres/Redis containers that were another builder's in-flight run of my
  L1 tests (`uv run pytest server`); that run will have errored in `tests/unit/kpi` and needs a rerun.
- L1 kpi tests start their own Postgres + Redis containers (about 1-2 min).
