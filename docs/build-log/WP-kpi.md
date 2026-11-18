# WP-kpi build log

## Done (ticked)
Run 1: 3.5 (consumer half; producer already in hooks), 3.30, 3.84, 9.2, 9.3, 9.6, 9.8, 9.9, 9.10-9.14,
9.21-9.23, 9.28, 9.30-9.36, 9.51.
Run 2: 9.4, 9.17, 9.18, 9.19, 9.20, 9.24, 9.25, 9.26, 9.29, 9.46, 9.47, 9.38 (see the P311 note below).
Run 3: 9.7, 9.27, 9.48, 9.49, 9.50, 9.39-9.45.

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
- Run 3: `kpi/crosscheck.py` daily cost cross-check (hourly loop, lock `kc:api:job:cost-cross-check`): previous UTC
  day `SUM(spend)` of `LiteLLM_SpendLogs` over `LITELLM_SPEND_DATABASE_URL` (asyncpg) vs `request_events`
  `cost_list_usd`; tolerance max($0.01, 1%); stored in `settings` `kpi.cost_cross_check` (ok/mismatch/skipped, a
  skipped day is retried); Cost route field `cost_cross_check` (admin, scope all only; openapi regenerated).
  Role (parent-approved edit of WP-release files): `ops/postgres/init-databases.sh` creates `litellm_spend_ro`
  (CONNECT litellm, USAGE public) and an event trigger in the litellm DB that grants SELECT on
  `LiteLLM_SpendLogs` whenever a CREATE/ALTER TABLE runs (warning, never an error) plus an immediate grant if it
  exists; skipped when `PG_PASSWORD_LITELLM_SPEND_RO` is empty. New secret in `dev-env.sh`; compose passes it
  to postgres and `LITELLM_SPEND_DATABASE_URL` to keyconnect-api (both `:-`, so stale `.env` files still boot,
  the cross-check then reports skipped). Existing pgdata volumes need `down -v` (init scripts run once).
- L2 run 3: `test_kpi_litellm.py` (`in_api()` runs a script inside keyconnect-api), `test_kpi_insight.py` (C2:
  real `insight.run_once` + real `outbound.fetch` with a public resolver and a MockTransport fake AA, clock =
  `now_ms` argument). L3: `tests/e2e/kpi.spec.ts` (parent-approved, WP-web's dir) over `mockApi`; web fixes in
  `server/web/src/views/accounts.js` (unknown window: "Usage unknown, shared use paused", no segments/no %) and
  `metrics.js` (null cost change -> "- vs previous period").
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
1. 9.5 (gift giver), 9.15, 9.16, 9.37 (list price, sibling estimates) wait on WP-gateway: `hooks._event` must set
   `gift_giver_id`, `pinned`, and `cost_estimate` + sibling pricing; `cost_list_usd` is LiteLLM's
   `response_cost` from the served map, so 9.15/9.16 are pricing tests (gateway map/hook). KPI side already sums
   `cost_list_usd` and reports `estimate`. When 9.5's strict xfail in `test_kpi_stream.py` flips, drop it, tick.
2. 9.1: tick once 9.5/9.15/9.16/9.37 pass (every KPI-side behaviour is implemented and tested).
3. 9.44 decision: with 0 requests the E430 empty state stands in for the tiles (no success-rate tile is rendered);
   the "-" is asserted on the cost-change tile ($0 previous period) and NaN/Infinity/+100% absence on both.

## Requests to other WPs
- WP-web: run 3 changed `views/accounts.js` (unknown window copy, no %) and `views/metrics.js` (cost change "-"),
  parent-approved; vitest 33 and web.spec/smoke still green.
- WP-gateway: (a) set `RequestEvent.gift_giver_id` (the gift's giver) in `hooks._event`; L2
  `test_kpi_stream.py::test_sources_own_gift_and_spare` is `xfail(strict)` on exactly that (9.5 stays
  unticked until it flips). (b) set `RequestEvent.pinned=True` for every turn that carried a pin, and
  `cost_estimate` for sibling-priced models.
- WP-release: the spend role is now in `init-databases.sh` (WP-kpi commit bf1a59d, parent-approved); config file key
  `modelInsight.map` still open.
- WP-web: KPI shapes unchanged by the rollups.

## Known issues
- Run 3: `web.spec.ts` E419 (Linux verification on /download) fails on slot 3 in all 3 projects: not WP-kpi
  (download/update files). Ruff: `tests/release/test_release_supply_chain.py` (uncommitted, WP-release) E501 and 6
  files unformatted (`db/__init__.py`, `db/models.py`, `settings.py`, `test_db.py`, `test_migrations.py`, that test):
  other WPs' commits. Full `uv run pytest server -q`: 843 passed.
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

## Run 4
No task closed: every open 9.x task is still blocked on WP-gateway (checked at HEAD ee1615b).
- 9.5: `hooks._event` (`server/plugin/src/keyconnect_plugin/hooks.py`) still never sets `gift_giver_id` (nor
  `pinned`); the strict xfail in `tests/integration/test_kpi_stream.py::test_sources_own_gift_and_spare` stays.
- 9.16, 9.37: no sibling / all-family pricing exists anywhere (`cost_estimate` is declared in `events.py` but never
  set); the success hook must price unknown models (spec usage-kpis "Unknown model prices are estimates").
- 9.15: cost is LiteLLM's `response_cost` from WP-gateway's served map (`catalog/rules.py` writes
  `input_cost_per_token` / `cache_read_input_token_cost`); the KPI side only sums `cost_list_usd`. Kept as a
  gateway pricing test, as in run 3.
- 9.1: tick once the four above pass.
No manual-only tasks in group 9.

## Run 5 (slot 3; combined leftovers builder for WP-kpi/accounts/sharing/gateway-conformance)
Ticked: 9.5, 9.15, 9.16, 9.37, 9.1. Group 9 is complete.
- 9.5: WP-gateway's `hooks._event` now sets `gift_giver_id`/`pinned`; strict xfail dropped from
  `test_kpi_stream.py::test_sources_own_gift_and_spare`, green on slot 3.
- 9.15/9.16 L1: `server/api/tests/unit/kpi/test_kpi_pricing.py`: cost from LiteLLM's real `cost_per_token` over a
  served-map entry ($3/$15/$0.30 per 1M; 1.5M prompt incl. 500k cache read + 200k out = $6.15) and from
  `keyconnect_plugin.hooks.estimate_cost` (siblings $3/$15/$0, OpenAI $60 -> $15, estimate), summed by the Cost tab.
- 9.37 L2: `test_kpi_scenarios.py::test_new_family_model_is_costed_at_the_top_price_as_an_estimate` (model
  `newco<tag>/model-1`, fake answers 1M prompt tokens; `request_events` cost = 1M x top input price of any family in
  the served map, `cost_estimate` t; Cost tab `cost_usd` includes it, model row `estimate`).
- For WP-gateway (not fixed, not my path): `hooks.estimate_cost` takes `usage["input"]` = `prompt_tokens`, which
  already includes cached tokens for chat/Anthropic usage, and adds `cache_read x price` on top: unknown-price
  models with cache reads are over-counted (no test covers that; E348/E3015 have no cache reads).
- Full `uv run pytest server -q`: 910 passed. Ruff/format/mypy clean.
