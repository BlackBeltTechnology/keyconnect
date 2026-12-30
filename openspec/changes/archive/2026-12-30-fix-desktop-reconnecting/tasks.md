# Tasks

TDD: every task writes its test first and sees it fail before the fix.

## 1. Diagnose an affected deployment (waits for the user)

Waiting for the user: reading a user's app token was declined, and this work has no access to an affected deployment.
Both tasks run on an affected deployment, with the operator's access.

- [ ] 1.1 On an affected deployment, with the operator's access: open `/api/app/events` (or `/api/public/stream-check`, which needs no token) through its edge for 2 minutes; record when bytes and heartbeats arrive and whether the server closes the stream. Verify: finding written here (buffered, cut by a proxy, closed by the server, or arriving).
  At archive (2026-12-30): not done, needs the operator's access to an affected deployment. The product fixes (stream check, footer rule) shipped in 0.5.0.
- [ ] 1.2 If buffered or cut: read that deployment's edge and ingress/load-balancer config and name the setting. If closed by the server: read keyconnect-api logs for `session.revoked` and the re-check that failed. Verify: cause named here.
  At archive (2026-12-30): not done, needs the operator's access to an affected deployment. The product fixes (stream check, footer rule) shipped in 0.5.0.

## 2. Edge contract

- [x] 2.1 Test first: `/api/public/stream-check` (L1: comments every 2 s for 20 s, no data, 429 on the 7th per minute) and a conformance check through the edge (first comment within 5 s). Verify: fails against an edge with buffering on (test edge variant), passes on the default edge. Done: `test_websec_streamcheck.py` (red: no route, then 2 passed); `test_verify_checks.py` stream breaks (buffer, gzip, stall, old API) red then green; slot 3 `deploy.sh verify` "all 11 rules passed" incl. `event-stream`; `tests/conformance/test_edge_stream.py` 2 passed (Caddy edge passes, in-process buffering proxy fails with the hint). Finding: Traefik's `buffering` middleware (our body caps) holds every response: pinned traefik v3.8 in front of slot 3 failed `event-stream`, with `disableResponseBuffer: true` passed.
- [x] 2.2 Edge modules: unbuffered, uncompressed, long read timeout for `/api/app/events` in every shipped edge (Caddy, Traefik, nginx examples). Verify: 2.1 green for each deploy example leg. Done: Caddy (shared `keyconnect.caddy`) and nginx already streamed; Traefik `disableResponseBuffer: true` on both cap middlewares (traefik-edge, behind-traefik); HAProxy unchanged. Example legs with `KC_EXAMPLE_TAG=s3`, each "verify: all 11 rules passed" incl. `event-stream`: traefik-edge, behind-traefik, single-host, caddy-edge-import, nginx-edge, behind-caddy, behind-load-balancer all passed (three needed a rerun after Keycloak/LiteLLM health timeouts under host load).
- [x] 2.3 `deploy.sh verify` runs the stream check. Verify: `uv run pytest ops/deploy`. Done: rule `event-stream` in `CHECKS` (verify runs it in `up`/`upgrade`/`verify`); `uv run pytest ops/deploy` green bar `test_index_links_every_example_and_the_spec_lists_them` (fails on the base commit too: `all-external` missing from the examples index).
- [x] 2.4 Client test: a fake server streaming heartbeats every 30 s for 10 simulated minutes keeps "Connected"; one that stops answering shows "Reconnecting…" once neither stream nor poll worked for 60 s. Verify: `cargo test --manifest-path client/src-tauri/Cargo.toml --test flows`. Done: `flows.rs` `heartbeats_keep_connected_for_ten_minutes`, `server_gone_shows_reconnecting_after_a_minute_without_contact`, `stream_cut_at_once_stays_connected_and_backs_off` (compile-red, then 16/16 green, 4 repeated runs).
- [ ] 2.5 On an affected deployment, with the operator's access (waits for the user): fix its edge and confirm the footer says "Connected" for 10 minutes. Verify: a screenshot.
  At archive (2026-12-30): not done, needs the operator's access to an affected deployment. The product fixes (stream check, footer rule) shipped in 0.5.0.

## 3. Footer (decided: simplest form)

- [x] 3.0 Decision recorded (user: "best practice, user-friendly and simple"): "Connected · <host>" whenever the app reached the server in the last 60 s by stream or poll; "Reconnecting… · <host>" only when neither worked for 60 s (replaces "Reconnecting" and "Offline"); no "delayed" line; quiet reconnect with backoff; stream drops logged. Done: proposal, design and spec delta updated.
- [x] 3.1 Footer by last contact, reconnect backoff, drop log; client tests first. Verify: `cargo test --manifest-path client/src-tauri/Cargo.toml` and `npm run test:ui --prefix client`. Done: `link_footer_and_polling_rules`, `link_reconnect_backoff` + the 2.4 tests; `cargo test` all green (130); `npm run test:ui --prefix client` 272 passed (12.40 checks both states and dot colours).

## 4. Docs

- [x] 4.1 Deploy troubleshooting "The app says Reconnecting" and edge requirements. Verify: `ops/docs-impact.py` exits 0. Done: docs/deploy.md "Event streams through the edge" + "The app says Reconnecting", members footer table, examples README + behind-traefik README, 11 rules in install.md; `ops/docs-impact.py` exit 0, `tests/release/test_docs_site.py` 4 passed.
