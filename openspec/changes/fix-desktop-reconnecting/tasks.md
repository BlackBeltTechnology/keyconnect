# Tasks

TDD: every task writes its test first and sees it fail before the fix.

## 1. Diagnose cluster1 (decides what ships)

- [ ] 1.1 Ask the user's OK, then read the app's refresh token through the app's own debug export to a 0600 file (never on a command line, never in shell history), and open `/api/app/events` on cluster1 with a small script for 2 minutes; record when bytes and heartbeats arrive and whether the server closes the stream. Delete the file after. Verify: finding written here (buffered, cut by a proxy, closed by the server, or arriving).
- [ ] 1.2 If buffered or cut: read the cluster1 Caddy and ingress/load-balancer config and name the setting. If closed by the server: read keyconnect-api logs for `session.revoked` and the re-check that failed. Verify: cause named here; sections 2 and 3 updated to match before any code.

## 2. Edge contract

- [ ] 2.1 Test first: `/api/public/stream-check` (L1: comments every 2 s for 20 s, no data, 429 on the 7th per minute) and a conformance check through the edge (first comment within 5 s). Verify: fails against an edge with buffering on (test edge variant), passes on the default edge.
- [ ] 2.2 Edge modules: unbuffered, uncompressed, long read timeout for `/api/app/events` in every shipped edge (Caddy, Traefik, nginx examples). Verify: 2.1 green for each deploy example leg.
- [ ] 2.3 `deploy.sh verify` runs the stream check. Verify: `uv run pytest ops/deploy`.
- [ ] 2.4 Fix the cluster1 deployment and confirm the footer says "Connected" for 10 minutes. Verify: client UI test (fake server streaming heartbeats every 30 s for 10 simulated minutes keeps "Connected"; one that stops shows "Reconnecting" after 90 s), and a screenshot on cluster1.

## 3. Footer wording (after the user decides)

- [ ] 3.1 If chosen: footer "Connected · <host>" plus "Live updates delayed" while polls succeed and the stream is down; spec delta and client UI test first. Verify: `npm run test:ui --prefix client`.

## 4. Docs

- [ ] 4.1 Deploy troubleshooting "The app says Reconnecting" and edge requirements. Verify: `ops/docs-impact.py` exits 0.
