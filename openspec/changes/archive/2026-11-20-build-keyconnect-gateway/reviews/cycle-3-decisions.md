# Doubt-review cycle 3: reconciled decisions (final cycle)

Binding together with cycles 1 and 2; this file wins on conflict. Sources: /tmp/kc-review/c3-*.md.
Stop condition: 3 cycles reached. Remaining findings were mechanism gaps and drift, fixed below.

## Stale text (drift)
- F1 KPI data comes from KeyConnect's `request_events` table only; LiteLLM spend logs are read only for a cost cross-check (fix D10, proposal capabilities, usage-kpis).
- F2 `/key/info` cache is 15 s (fix D3). The cache bust on revoke and group move goes through Redis pub/sub to every keyconnect-api replica.
- F3 SSE path is `/api/app/events` (fix D12).
- F4 D16: CI builds no update manifest; it signs update files. Caddy forwards only the four allowlisted POST `/v1` paths to LiteLLM.
- F5 Proposal stack lists `redis-kc` and `backup`; identity capability text says "admins only as LiteLLM users; member keys as team keys".
- F6 tasks.md is regenerated (no Prometheus/Grafana).

## Hot path and state
- F7 The routing strategy reads membership, sharing rules and the ledger only from `redis-kc` (membership mirrored there by keyconnect-api on every change, rehydrated from Postgres at start). `/v1` never calls keyconnect-api. The LiteLLM team on a key is not used for decisions; KeyConnect's membership store is the only group source for routing.
- F8 Reservations: the strategy computes the candidate account first, then reserves in that account's unit; the estimate is per (caller, model, account plan size): the caller's median token cost converted with the account's observed tokens-per-percent (default 0.5% of the window, or 0.5% of the weekly budget). Reservation is idempotent per request id, so repeated strategy calls don't double-reserve.
- F9 Ledger contents (all in `redis-kc`): window usage, reservations, gifts and their reservations, cooldowns, pins, 15-minute active sets, rolling-7-day settled spend per account (written by the success hook from the request cost), tokens-per-percent, pace history, membership, sharing rules. The dollar gate counts gift reservations too.
- F10 Request events: the hooks write to a Redis stream in `redis-kc` (bounded 24 h); keyconnect-api consumes it into `request_events`; if keyconnect-api is down events wait in the stream; overflow beyond 24 h is counted and alerted.
- F11 Expired token on first use: the strategy skips an account whose access token is past expiry and asks keyconnect-api (async) to refresh; the request goes to the next source. No synchronous refresh in the request path.
- F12 Auth failures: a provider 401 triggers one refresh; a 403 does not (it is classified as a provider refusal and returned). Refreshes are limited to one per account per 60 s.
- F13 "Refresh failing" = 3 failures and 15 minutes since the first, OR access token expired while refresh is failing, whichever comes first; the account is then unroutable and labelled "refresh failing".
- F14 Pins and signatures: a pinned conversation keeps its account while the account has any room for the caller; the taper and the limit do not move an in-progress conversation until the account reaches the hard limit or a cooldown; then the next turn moves and, if the provider rejects the signature, the provider's error is returned (documented). The "sticky" KPI counts kept pins.
- F15 `previous_response_id`: used as a conversation key only if seen in KeyConnect's own pin map (the strategy records response ids it routed); otherwise ignored for routing.
- F16 Header-less accounts: providers with neither usage endpoint nor headers are `rate_limited` plans (sharing on/off by concurrency), never window-gated.
- F17 Failover KPIs are conditional on the retry spike; without retry, "failover count" is always 0 and the tab hides it.

## Identity, keys, admins
- F18 Key suspension = LiteLLM `/key/block` (unblock on restore), within 60 s on every replica (spike: block endpoint on the pinned version; fallback: delete and re-issue with owner notice). A user back to exactly one group gets keys unblocked; gifts and asks don't come back.
- F19 Moving a key's team uses `/key/update` with the new `team_id` (spike; fallback: re-issue the key with the same secret if LiteLLM allows a custom key value, else a new key and owner notice).
- F20 0 or 2+ groups: the user's own accounts pause (owner notified); they resume when the user is back in exactly one group.
- F21 Keycloak admin console: the `keyconnect-admin` role is a composite that includes `realm-management` roles (manage-users, view-users, manage-groups... of the `keyconnect` realm); admins sign in to the console at `kcadmin.<domain>` behind the gate. Realm export holds it.
- F22 Admin gate session: 8 h lifetime; `/internal/authz` re-checks role and session against the membership store on every request.
- F23 Sixth admin: the gate refuses `gateway.<domain>` for admins beyond the first 5 (ordered by admin grant time) with "LiteLLM admin seats are full", so LiteLLM never auto-creates a 6th user.
- F24 Admin disable: only an edit of `kc_status: paused` made outside KeyConnect's write log counts as an admin disable; KeyConnect's own pauses are tagged `kc_paused_by: keyconnect`.
- F25 Duplicate-account check: answered only after the provider login completes and the provider id is known (no probing before login), with the same generic message; attempts are rate-limited and audited.
- F26 Provider scope: the closed list in subscription-accounts is v1 (Claude, ChatGPT, Copilot, Gemini, Kimi, Z.ai GLM + API-key vendors); "the rest of 9router's list" are later changes, one per provider.

## Clients, routes, release
- F27 Route classes: OIDC login-start and callback (`/api/web/auth/*`) are their own class (login transaction cookie); back-channel logout moves to `/api/keycloak/backchannel-logout` (logout-token class); static web client assets are public (no data); `/api/events` does not exist.
- F28 The app sends `X-KeyConnect-App: <version>` on every `/api/app/*` call; the server answers 426 below `minAppVersion`; update endpoints never answer 426.
- F29 Open in app: the app accepts `/api/public/config` only if the issuer is `https://<same host>/auth/...` (same origin as the server address), else refuses.
- F30 BFF and keyconnect-api session refresh: single flight per session through a Redis lock shared by all keyconnect-api replicas.
- F31 Break-glass LiteLLM UI: not published; reached with `docker compose exec` / an SSH tunnel to the container network (documented). Only 80/443 are published.
- F32 Rollback guard covers Keycloak and Postgres too: CI checks Keycloak and Postgres major versions between releases; a rollback across a Keycloak or Postgres major restores the backup.
- F33 Caddy accepts `%2F` only inside `/v1/models/{id}` (decoded to `/`); elsewhere encoded slashes are rejected.
- F34 Update files: macOS `.app.tar.gz` + `.sig`, Windows `.msi` + `.sig`, AppImage + `.sig`; listed in the installer set; public at `/updates/<version>/…`; installers at `/downloads/<version>/…` via signed URLs.
- F35 Postgres: each database owned by its service; keyconnect-api has a read-only role on LiteLLM's spend tables only.
- F36 Keycloak event listener: a small Keycloak SPI jar (`keyconnect-events`) built in CI and added to the Keycloak image with the theme.
- F37 Answer slider maximum = min(biggest gift, limit − gifts given); per-provider highest limit is bounded 10..group highest, in steps of 5.
- F38 Dollar-plan gifts: dollars per rolling 7 days; reservation and release work on the rolling 7-day spend; "every week" label.
- F39 Subscription fee: optional; empty = no "value vs fee" line.
- F40 Loopback: the app binds both 127.0.0.1 and ::1 on the provider port; the server accepts `localhost`, `127.0.0.1` or `[::1]` as the redirect host.
- F41 Model insight appears in the Performance tab next to each model; "remaining quota" = the caller's room on the accounts serving that model.
- F42 Mockup divergences listed in specs are D13 exceptions: "Usage unknown, shared use paused", ask-limit messages, "Paused by an admin", Linux per-format verify commands, devices list details; the mockup's data rows that no spec defines (if any) are illustrative only.
