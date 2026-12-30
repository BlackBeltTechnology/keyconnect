## Why

On an affected deployment (`<domain>`) the desktop app (0.4.0, macOS) works but its footer keeps saying
"Reconnecting". The footer says "Connected" only while the live event stream `/api/app/events` delivers data; the
server sends a heartbeat every 30 seconds, and the app treats 90 seconds of silence as a lost stream and falls back to
polling. The API answers normally through Caddy, so the likely cause is a proxy or load balancer in front of
keyconnect-api that buffers or cuts the stream. Not yet confirmed: it needs the app's token or the cluster's proxy
config. Nothing in our checks tests that an edge passes the stream through unbuffered, so a deployment can break live
updates without anyone noticing.

## What Changes

- **Diagnose first, before any fix is chosen:** confirm the cause on an affected deployment, with the operator's access. Candidates: a buffering proxy or load
  balancer in front of Caddy; the stream closed by the server (`session.revoked` from a failing session re-check, then a
  reconnect loop); a client timeout. The cause decides which of the parts below ship.
- **Edge rule (if the cause is a proxy):** every edge SHALL pass `/api/app/events` through unbuffered and keep it open.
  A public, data-free `GET /api/public/stream-check` lets `deploy.sh verify` and the conformance suite check any edge
  without a user token (a deploy check has none).
- **Simpler footer (decided: "best practice, user-friendly and simple"):** the footer reads "Connected · <host>"
  whenever the app reached the server in the last 60 seconds, by stream or by poll, and "Reconnecting… · <host>" only
  when neither worked for 60 seconds (this replaces both "Reconnecting" and "Offline"). No second "delayed" line. The
  stream reconnects quietly with backoff, polls keep the data fresh while it is down, and the app logs stream drops.

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `edge-route-contract`: new requirement "Event stream passes through unbuffered".
- `desktop-client`: "Connection state in the footer" (Connected / Reconnecting… by last contact) and "Stream
  heartbeat and resync" (quiet reconnect with backoff, drops logged, scenario for a correctly configured edge).

## Impact

- Edge examples in `docs/deploy/examples` (Caddy, Traefik, nginx, HAProxy): no response buffering or compression for
  the event streams.
- keyconnect-api: public `GET /api/public/stream-check`.
- `tests/conformance` and `ops/deploy` verify: rule `event-stream` (first comment within 5 s).
- Desktop app `client/src-tauri/src/events.rs` (footer, backoff, drop log).
- The affected deployment's config (outside this repo if it is a separate ingress).
- Docs: deploy troubleshooting ("footer says Reconnecting").

## Discipline Skills

`systematic-debugging`, `observability-instrumentation`
