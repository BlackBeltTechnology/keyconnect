# WP-kpi build log

## Done (ticked)
Run 1: 3.5 (consumer half; producer already in hooks), 3.30, 3.84, 9.2, 9.3, 9.6, 9.8, 9.9, 9.10-9.14,
9.21-9.23, 9.28, 9.30-9.36, 9.51.
Run 2: 9.4, 9.17, 9.18, 9.19, 9.20, 9.24, 9.25, 9.26, 9.29, 9.46, 9.47, 9.38 (see the P311 note below).

## Built
- `kpi/consumer.py`: `kc:stream:requests` -> `request_events`. Insert (ON CONFLICT DO NOTHING) then XACK; own
  pending list first, XAUTOCLAIM (60 s idle) for dead replicas; Postgres down = nothing acked. Overflow:
  `GAP_LUA` compares `entries-added - length` with the group's `entries-read`, INCRBYs
  `kc:stream:requests:dropped`, moves the group past the gap (counted once across replicas), then opens the
  `request_events_dropped` operator alert. Non-UUID account/gift ids are recorded as NULL (logged), not dropped.
- Rollups (run 2, P311): migration `0003_wp_kpi_rollup` adds `request_rollup` (sums per 3600 s and 86400 s
  bucket x group x user x model x family x source x status class) and `request_rollup_hist` (log bins, ratio
  1.2, of TTFT/latency/speed of successful requests per bucket x group x model, with value totals). Statement
  triggers with transition tables on `request_events` INSERT/DELETE keep them in the same transaction (only
  rows really inserted count, so consumer redelivery and psql seeds both work; deletes subtract). Backfilled.
- `kpi/queries.py`: every tab aggregates one row source (`source()`): raw rows (`requests` = 1) for small reads,
  exact `percentile_cont`; for 7d/30d, scope group/all and more than `ROLLUP_MIN_ROWS` (50k) requests, temp
  tables (ON COMMIT DROP) built once per read from whole rollup buckets + raw rows of the two edge buckets;
  percentiles there are nearest rank over the bins (bin mean: exact for one value, within the 20% bin otherwise). Whole days from the daily rollup, whole
  hours at the edges from the hourly one, raw rows only for the sub-hour edges.
  `buckets.py`, 7 routes in `routes/kpi.py` live. Rates are fractions, `*_pct` are percent.
- `kpi/ledger.py` (Accounts windows/split/freshness/spend, room), `kpi/insight.py` (AA fetch, 24 h / 1 h, map
  from config `modelInsight.map`), `kpi/purge.py` (hourly; deletes rows older than 90 d and rollup buckets
  before the cutoff - 1 d), `kpi/service.py` (job locks `kc:api:job:kpi-purge`, `kc:api:job:aa-fetch`;
  `read_session()` sets `work_mem = 64MB`).
- L2: `tests/integration/test_kpi_scenarios.py` (run 2) maps the kc world onto fresh Keycloak users/groups so
  real gateway requests can be read through the BFF KPI API; `pg_user`/`pg_account`/`seed` helpers (psql).

## Decisions
- P311: parent chose rollups (not a result cache). The parent asked for the consumer to maintain them "in the
  same transaction"; a statement trigger on `request_events` does exactly that inside the consumer's insert
  transaction and also covers rows seeded by tests and the purge.
- Sticky hit rate = sticky / pinned turns (`RequestEvent.pinned`, consumer stores `pinned or sticky`).
- `failover_count` always reported (`queries.RETRY_ENABLED = True`).
- "Used from others" = cost of rows with source gift or spare / the person's cost (null when cost 0).
- Accounts tab: stale window -> `used_pct` null and parts 0; dollar plans: `spend_7d_usd`; value this month from
  `request_events`. Room only for accounts the caller may use.
- Model insight: AA id = `slug` (else `id`); explicit map in the config file. Admin without group sees every
  mapped model; member without group none.
- Admin no group: me/group -> 200 `meta.no_group`; admin in 2+ groups -> 403. People with scope me -> 400.
- L2 9.25/9.29 delete every `request_events` row of the slot's own stack ("fresh stack"); 9.47 "Postgres down"
  = the keyconnect database refuses connections (`ALLOW_CONNECTIONS false` + terminate backends), because
  LiteLLM shares the container and needs its own database to authenticate keys; the outage lasts the 600
  requests, not 10 min (the stream bound is 24 h). 9.46 simulates the crash by reading 500 entries as the api
  container's consumer name and inserting them without ack while the container is killed.

## Next (in order)
1. 9.1 / 9.7 / 9.48: LiteLLM spend cost cross-check. Planned design (not started): a daily job (`kc:api:job:`
   lock) sums `"LiteLLM_SpendLogs".spend` by `"startTime"` for the previous UTC day over
   `LITELLM_SPEND_DATABASE_URL` (setting already exists), compares with `request_events` cost, logs the result
   and stores it in `settings` key `kpi.cost_cross_check`; unreachable DB or no URL -> logged "skipped". The
   Cost route (admin, scope all) may return the stored result as an additive field (regenerate openapi.json).
   Needs the read-only role from WP-release (`ops/postgres/init-databases.sh`), SQL to send:
   `CREATE ROLE litellm_spend_ro LOGIN PASSWORD '<PG_PASSWORD_LITELLM_SPEND_RO>'; GRANT CONNECT ON DATABASE
   litellm TO litellm_spend_ro;` and, once LiteLLM has created its tables (as owner `litellm`): `GRANT USAGE ON
   SCHEMA public TO litellm_spend_ro; GRANT SELECT ON "LiteLLM_SpendLogs" TO litellm_spend_ro;` (no default
   privileges: the verification-token table must stay unreadable, 9.7). The conformance spend-log contract
   test is protocol-conformance's.
2. 9.27/9.49/9.50 (fake Artificial Analysis over https from keyconnect-api: allowlist/resolver injection).
3. 9.15, 9.16, 9.37 (list price, sibling estimates): needs WP-gateway (hook sets `cost_estimate`, sibling
   pricing); KPI side already sums `cost_list_usd` and `estimate`.
4. 9.39-9.45 are WP-web's L3 pages over these routes.

## Requests to other WPs
- WP-gateway: (a) set `RequestEvent.gift_giver_id` (the gift's giver) in `hooks._event`; L2
  `test_kpi_stream.py::test_sources_own_gift_and_spare` is `xfail(strict)` on exactly that (9.5 stays
  unticked until it flips). (b) set `RequestEvent.pinned=True` for every turn that carried a pin, and
  `cost_estimate` for sibling-priced models.
- WP-release: read-only spend role (above); config file key `modelInsight.map`.
- WP-web: KPI shapes unchanged by the rollups.

## Known issues
- P311 measured on slot 2 (shared Docker VM, `KC_PERF=1`, about 4 min: 1M-row insert with the trigger, 200
  reads, delete). Before (raw rows): overview 0.55-0.7 s, performance about 2 s per read. First rollup version
  (daily + raw edge days, 5% bins): p95 2.0-2.8 s (temp-table inserts of about 66k edge rows and 100k bins).
  Now (days, then hours, raw sub-hour; 20% bins): p95 per tab overview 338 ms, cost 384, performance 317,
  reliability 94, people 117; overall p95 < 500 ms, test green. The trigger makes the 1M-row seed insert
  about 100-220 s and the delete about 135 s; deletes leave zero-valued rollup rows until the purge drops their
  buckets.
- A shared slot DB that ran an earlier 0003 (5% bins) needs `kc_rollup_bin` replaced and the rollups rebuilt
  (0003 changed before release; only slot 2 had it).
- L1 kpi tests start their own Postgres + Redis containers (`kc-kpi-*`, about 1-2 min); the Redis fixture now
  waits for PING (a fresh container refused the first command).
