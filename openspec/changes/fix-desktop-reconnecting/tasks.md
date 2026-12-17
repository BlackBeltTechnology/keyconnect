# Tasks

TDD: every task writes its test first and sees it fail before the fix.

## 1. Diagnose an affected deployment (waits for the user)

Waiting for the user: reading a user's app token was declined, and this work has no access to an affected deployment.
Both tasks run on an affected deployment, with the operator's access.

- [ ] 1.1 On an affected deployment, with the operator's access: open `/api/app/events` (or `/api/public/stream-check`, which needs no token) through its edge for 2 minutes; record when bytes and heartbeats arrive and whether the server closes the stream. Verify: finding written here (buffered, cut by a proxy, closed by the server, or arriving).
- [ ] 1.2 If buffered or cut: read that deployment's edge and ingress/load-balancer config and name the setting. If closed by the server: read keyconnect-api logs for `session.revoked` and the re-check that failed. Verify: cause named here.

## 2. Edge contract

- [ ] 2.1 Test first: `/api/public/stream-check` (L1: comments every 2 s for 20 s, no data, 429 on the 7th per minute) and a conformance check through the edge (first comment within 5 s). Verify: fails against an edge with buffering on (test edge variant), passes on the default edge.
- [ ] 2.2 Edge modules: unbuffered, uncompressed, long read timeout for `/api/app/events` in every shipped edge (Caddy, Traefik, nginx examples). Verify: 2.1 green for each deploy example leg.
- [ ] 2.3 `deploy.sh verify` runs the stream check. Verify: `uv run pytest ops/deploy`.
- [ ] 2.4 Client test: a fake server streaming heartbeats every 30 s for 10 simulated minutes keeps "Connected"; one that stops answering shows "Reconnecting…" once neither stream nor poll worked for 60 s. Verify: `cargo test --manifest-path client/src-tauri/Cargo.toml --test flows`.
- [ ] 2.5 On an affected deployment, with the operator's access (waits for the user): fix its edge and confirm the footer says "Connected" for 10 minutes. Verify: a screenshot.

## 3. Footer (decided: simplest form)

- [x] 3.0 Decision recorded (user: "best practice, user-friendly and simple"): "Connected · <host>" whenever the app reached the server in the last 60 s by stream or poll; "Reconnecting… · <host>" only when neither worked for 60 s (replaces "Reconnecting" and "Offline"); no "delayed" line; quiet reconnect with backoff; stream drops logged. Done: proposal, design and spec delta updated.
- [ ] 3.1 Footer by last contact, reconnect backoff, drop log; client tests first. Verify: `cargo test --manifest-path client/src-tauri/Cargo.toml` and `npm run test:ui --prefix client`.

## 4. Docs

- [ ] 4.1 Deploy troubleshooting "The app says Reconnecting" and edge requirements. Verify: `ops/docs-impact.py` exits 0.
