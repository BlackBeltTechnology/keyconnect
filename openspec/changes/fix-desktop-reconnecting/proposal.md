## Why

On `keyconnect.cluster1.judo.technology` the desktop app (0.4.0, macOS) works but its footer keeps saying
"Reconnecting". The footer says "Connected" only while the live event stream `/api/app/events` delivers data; the
server sends a heartbeat every 30 seconds, and the app treats 90 seconds of silence as a lost stream and falls back to
polling. The API answers normally through Caddy, so the likely cause is a proxy or load balancer in front of
keyconnect-api that buffers or cuts the stream. Not yet confirmed: it needs the app's token or the cluster's proxy
config. Nothing in our checks tests that an edge passes the stream through unbuffered, so a deployment can break live
updates without anyone noticing.

## What Changes

- **Diagnose first, before any fix is chosen:** confirm the cause on cluster1. Candidates: a buffering proxy or load
  balancer in front of Caddy; the stream closed by the server (`session.revoked` from a failing session re-check, then a
  reconnect loop); a client timeout. The cause decides which of the parts below ship.
- **Edge rule (if the cause is a proxy):** every edge SHALL pass `/api/app/events` through unbuffered and keep it open.
  A public, data-free `GET /api/public/stream-check` lets `deploy.sh verify` and the conformance suite check any edge
  without a user token (a deploy check has none).
- **Clearer footer (pending user decision):** while the server answers polls but the stream is down, the footer may
  say "Connected · <host>" with a quiet "Live updates delayed" instead of "Reconnecting". Not decided; the spec delta
  below keeps today's wording until the user chooses.

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `edge-route-contract`: new requirement "Event stream passes through unbuffered".
- `desktop-client`: "Stream heartbeat and resync" gains a scenario for a buffering proxy.

## Impact

- `ops/` edge modules (Caddy, Traefik, nginx examples): `flush_interval -1` / buffering off for `/api/app/events`.
- `tests/conformance`: stream check with heartbeats within 35 s; `ops/deploy` verify step.
- cluster1 deployment config (outside this repo if it is a separate ingress).
- Docs: deploy troubleshooting ("footer says Reconnecting").

## Discipline Skills

`systematic-debugging`, `observability-instrumentation`
