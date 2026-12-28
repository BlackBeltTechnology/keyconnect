## Context

The rule "Never disconnect the user; users never sign in again" applies to the desktop app's KeyConnect session (a
Keycloak offline session of the public client `kc-desktop`) and to provider accounts KeyConnect refreshes. The
proposal lists every path found, with evidence. This design fixes the ones KeyConnect controls.

## Goals / Non-Goals

**Goals:**
- The desktop app forgets a session only on a definitive answer that it is gone.
- An installed, running app never reaches the offline idle timeout.
- Restarts, upgrades and realm-sync leave offline sessions working (L2-proven).
- KeyConnect never disconnects a provider account on its own.

**Non-Goals:**
- The desktop "Sign in again" button for a provider account that needs login (another change builds it).
- Changing refresh-token rotation (an open question for the user).
- Browser session lifetimes (8 h idle, 30 d max stay as they are).

## Decisions

### D1. Only `invalid_grant` is "session gone"
`Oidc::token` maps a 400/401 to `Refused` only when the JSON body's `error` is `invalid_grant` (Keycloak's answer for
an unknown, expired, revoked or stale refresh token, and for a disabled user). `invalid_client`,
`unauthorized_client`, `invalid_request`, a body that is not JSON (a proxy page) and every other status are
`Network` (transient). The code exchange at sign-in uses the same mapping; its outcome is shown either way.

*Alternative:* keep 400/401 as refusal and special-case `invalid_client`. Rejected: any non-Keycloak 4xx (proxy, WAF)
would still sign people out.

### D2. A server 401 renews once, never signs out alone
The server answers 401 for an expired or unverifiable access token (laptop sleep, clock difference between server and
Keycloak hosts, a new signing key inside the JWKS refetch throttle) as well as for a revoked device. Keycloak decides:
on a 401, `Api` calls `Tokens::renew(rejected)` (drops the cached access token unless another caller already replaced
it, then refreshes single-flight) and repeats the request once. `invalid_grant` -> `SignedOut`. A second 401 after a
successful refresh is a transient error (`Network`), so the footer shows "Reconnecting…" and the app retries. The
event stream does the same on its own 401. A revoked device always fails the refresh: the server deletes the offline
session before it marks the device revoked (`security/devices.py:33-38`), so no extra server code is needed.

`forget_session` keeps queueing a revoke of the dead token (harmless cleanup), but it now only runs after
`invalid_grant`, so the app never revokes a live session.

### D3. Access-token expiry also on wall-clock time
`tokio::time::Instant` stops while the computer sleeps (macOS `CLOCK_UPTIME_RAW`, Linux `CLOCK_MONOTONIC`). The cached
access token is used only while both the monotonic and the wall-clock (`SystemTime`) deadlines are ahead. A clock
jumping back is covered by the monotonic check and by D2.

### D4. Background keep-alive for every account
A pure rule `keepalive::due(last, now)` says an account is due when it was never refreshed this run or its last
refresh is 12 hours or more ago (wall clock). A shell task checks every hour, and once right after start: for each
remembered account not showing "Sign in" it takes the pooled connection (resuming it if needed) and calls
`Tokens::refresh_now()`. `invalid_grant` marks the row "Sign in" (and signs out if it is the active one); every other
error waits for the next check. Each offline session is thus refreshed at least twice a day while the app runs.

### D5. Explicit offline lifetimes in the realm
`offlineSessionIdleTimeout` = 7,776,000 s (90 days), `offlineSessionMaxLifespanEnabled` = false. 90 days covers a
holiday or a long leave with the app not running; a running app refreshes daily (D4), so the idle limit is never
reached. No max lifespan: the session lasts until the person signs out, revokes the device, or an admin suspends
them. realm-sync applies the values to existing realms.

### D6. Start failures that are not "gone" are retried
When the active account cannot resume at start because the keychain cannot be read, or the server cannot be reached
and no remembered issuer exists, the stored token is kept (as today) and a background retry runs: 5 s doubling to 5
minutes, until it resumes, the row shows "Sign in" (definitive), or the person signs in or switches. While it waits
the footer shows "Reconnecting…" and the keychain notice reads "Sign-in could not be read from the keychain yet.
KeyConnect keeps trying; unlock the keychain or sign in." The view is unchanged.

### D7. Provider accounts: pause, never remove
A KeyConnect deployment missing in LiteLLM after a successful KeyConnect write was treated as an admin delete:
status "removed", gifts ended, refresh stopped. Now reconcile recreates the deployment and marks the account paused
by an admin (`admin_disabled`, `paused_by: admin`, "Paused by an admin"), audited `account.admin_delete_paused`. The
login stays alive (paused accounts are refreshed); the owner, a group admin or a realm admin resumes or disconnects
it. Keep-alive continues for a suspended owner (the 30-day cutoff goes): a restored person finds their accounts
working.

The restore rule (more than 20% missing: recreate unpaused, alert) also needs at least 2 missing deployments (user
decision 2026-12-28). Without that floor one admin delete on an install with fewer than 5 accounts counts as a restore
and the account is not paused. Implemented by task 11.2 of `group-admins-and-admin-plugin`.

## Risks / Trade-offs

- [A stolen desktop refresh token lives longer (90-day idle, no max)] -> it is in the OS keychain only; the person
  or an admin revokes the device on the website; suspension ends every session.
- [An admin who deletes a deployment in LiteLLM sees it come back paused] -> it is not routed; disconnecting is done
  in KeyConnect, which is the documented admin surface.
- [Keep-alive for suspended owners costs a provider refresh per account per keep-alive interval] -> negligible.
- [A pending revoke still gives up after 30 days (desktop-client "Sign out while offline") while an untouched
  offline session now lives 90 days] -> the device stays revocable on the website, as before.
- [A repeated server 401 now loops "Reconnecting…" instead of signing out] -> intended; the log names the 401.

## Migration Plan

realm-sync applies the new realm values on the next `up`/`upgrade`; existing offline sessions keep working and get
the new idle limit. Rollback: the previous release's realm file sets nothing, so Keycloak falls back to 30 days.

## Open Questions

- **Refresh-token rotation: decided (user).** Rotation with reuse detection stays on, with `refreshTokenMaxReuse` 1:
  a lost refresh answer (network cut, sleep mid-request) or a keychain write that fails before quit leaves the app
  holding the old token, and one retry with it succeeds. A third use of that token gets `invalid_grant`, so a copied
  token is still caught. Turning rotation off was rejected (a stolen refresh token would stay usable). Remaining: a
  restore of a Keycloak backup can still sign people out; documented in the restore steps.
