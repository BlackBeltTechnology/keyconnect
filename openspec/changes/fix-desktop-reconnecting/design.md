## Context

The desktop footer says "Connected" only while `/api/app/events` delivers data. An edge or proxy that buffers the
stream starves the app of heartbeats, so the footer flips to "Reconnecting" although every poll works. The user asked
for the simplest, user-friendly fix; the current desktop setup is already felt to be too complicated.

## Decisions

1. **Edge check without a token.** `GET /api/public/stream-check` sends a comment every 2 s for 20 s (same
   `Cache-Control: no-cache` and `X-Accel-Buffering: no` as `/api/app/events`), never data, 6 per minute per client
   address (rate-limit bucket `streamcheck`). Verify rule `event-stream` (deploy.sh verify, so every example leg and the
   conformance suite) passes when the first comment arrives within 5 s and no gap exceeds 5 s.
2. **Edges.** Caddy flushes `text/event-stream` at once and has no `encode`; nginx already has `proxy_buffering off`
   and a 600 s read timeout; HAProxy streams by default (300 s idle timeouts, heartbeat 30 s). Traefik's `buffering`
   middleware (our body caps) buffered every response, event streams and streamed answers included: found with the
   pinned traefik v3.8 in front of the test edge. Fix: `disableResponseBuffer: true` on both cap middlewares
   (Traefik 3.8+, keeps the request caps); README tells older Traefik to route `/api/app/events` without the
   middleware. Each shipped edge is proven by the `event-stream` rule in its example leg.
3. **Footer by last contact.** "Connected · <host>" when the app reached the server in the last 60 s, by stream (open
   or data) or by a successful poll; "Reconnecting… · <host>" otherwise; "Signed out" without a session. "Offline"
   is gone (it meant the same as the new "Reconnecting…").
4. **Quiet reconnect with backoff.** After a stream ends the app waits 1 s, doubling per stream that ended within 60 s
   of opening (or failed to open), capped at 60 s; a stream that stayed open 60 s resets it. While the stream is down
   the app polls every 60 s. Each drop is written to stderr (reason and how long the stream lasted; no token, no
   payload).

## Risks

- A proxy that cuts long streams after more than 20 s is not caught by the edge check; the app stays usable (polls)
  and logs the drops.
