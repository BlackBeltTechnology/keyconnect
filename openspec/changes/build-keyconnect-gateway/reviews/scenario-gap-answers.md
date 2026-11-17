# Gap answers: build-keyconnect-gateway scenario design

## Summary
Parts A, B, C and D raised 74 questions (A 14, B 23, C 19, D 18). Merging 8 duplicate pairs leaves 66 gaps (G1–G66).
Merged pairs: routing latency (A1/B16), slow redis-kc (A4/B15), fetch size caps (A8/C3), no priced sibling (B23/C15),
budget validity (B6/D17), signed installer URL (C2/D1), the X-KeyConnect-App header (C13/D16) and KPI latency (C18/D2).
Each answer follows design.md and the cycle 1–3 decisions (cycle 3 wins). For example, gifts end on accounts an admin removed,
and an ambiguous actor is recorded as "unknown admin", as design D17 says.
The 5 answers with the most product impact:
1. G2: upstream timeout is 120 s to first byte and 600 s in total. After that, the account gets the 30 s → 5 min back-off.
2. G3: a redis-kc command slower than 500 ms counts as unavailable, and that request runs in degraded mode (own accounts only).
3. G31: only `invalid_grant` (plus a GitHub 401 on the Copilot token exchange) means "needs login". Every other error retries, so a bad provider definition can't log out all of a provider's accounts.
4. G7: rate limits are configurable, with defaults of 10 sign-ins/min per IP, 120 API calls/min per user and 10 key creations/hour per user.
5. G65: when accounts are left out by the family or degraded rules, the caller gets 429 `keyconnect_no_room` with `Retry-After` set to the earliest reset among the accounts it may use. A pinned conversation never crosses family.

## Rate limits and timeouts
1. G1 [A#1, B#16] routing latency budget: strategy + reservation add ≤ 10 ms p95 / ≤ 25 ms p99 at 50 concurrent requests per replica; `GET /v1/models` ≤ 100 ms p95 with a warm `/key/info` cache.
   Reason: redis-kc is local and calls are atomic, so a tight budget is realistic and testable.
2. G2 [A#3] upstream timeout: 120 s to first byte and 600 s total. Either one firing counts as a timeout and starts the 30 s → 5 min back-off.
   Reason: long thinking turns need more than 60 s to first byte.
3. G3 [A#4, B#15] slow redis-kc trigger: a per-command timeout of 500 ms. When it fires, that request runs in degraded mode (in-memory copy, own accounts only). No circuit breaker in v1.
   Reason: 100 ms would flap under load; a per-request rule is simple to test.
4. G4 [A#2] cooldown streak reset: whichever comes first, the account's first successful response or a quiet period equal to the cap (15 min for 429s, 5 min for 5xx/timeouts). 429 and 5xx streaks use separate counters.
5. G5 [B#22] long non-streaming requests: they also renew their reservation every 2 min while open, like streams.
   Reason: with a 600 s total timeout, the 10-min TTL could otherwise expire while the request still runs.
6. G6 [B#5] duplicate-account attempts: 5 duplicate answers per user per rolling hour; the 6th gets 429 and is audited.
7. G7 [C#1] rate limits on sensitive endpoints: operator-configurable, and tests read the values from config. Defaults: sign-in 10/min per IP, KeyConnect API 120/min per user, key create 10/hour per user. Excess gets 429 with `Retry-After` until the window passes.
8. G8 [C#19] BFF refresh lock: lock TTL 10 s. A waiter re-reads once after the lock frees or expires; if it still has no fresh token, it answers a retryable 503.
9. G9 [D#5] SSE stall detection: the server sends a heartbeat comment every 30 s. After 90 s of silence the app treats the stream as down, polls every 60 s and keeps trying to reconnect.
10. G10 [A#8, C#3] size units and caps: MB = 10^6 bytes. Catalog and Artificial Analysis: 50,000,000 bytes. Provider model-list, OAuth and usage responses: 5,000,000 bytes. Over the cap, the fetch is aborted and counted as failed.

## Quota and sharing math
11. G11 [B#6, D#17] weekly budget and fee: budget is whole dollars, $1..$100,000. Fee is ≥ $0, with cents allowed. Empty, 0, negative, cents in the budget, or over the maximum are refused.
12. G12 [B#10] Copilot model with no multiplier: count it at the highest multiplier in the provider definition, marked estimate, and log it.
    Reason: this mirrors the "highest-priced sibling" rule for unknown prices (safe over-count).
13. G13 [B#11] concurrency split: floor per person; the owner's in-flight requests beyond the 1 held slot reduce the shared pool.
    Reason: never send more concurrent requests than the provider allows.
14. G14 [B#12] degenerate header deltas: a 0% or negative delta (window reset) is ignored and the previous observed rate is kept. With no previous rate, use the 0.5% default.
15. G15 [B#13] pace 90th percentile: nearest-rank method over complete hourly buckets only (partial buckets excluded). With 20 samples it is the 18th value.
16. G16 [B#14] a caller who isn't active yet: the caller always counts, so n = |active set ∪ caller|.
17. G17 [B#19] request across the gift remainder: each reservation comes from one lane. It uses the gift if the whole reservation fits; otherwise it uses the spare allowance (or is refused if there is none). An unused gift keeps serving while the account has any room (last-room rule).
18. G18 [B#21] strategy picks a different account on a repeat call: one reservation per (request id, account). The failed account's reservation is released when the strategy runs again.
19. G19 [B#23, C#15] unknown price with no priced sibling: use the highest price across all families, marked estimate. The model stays routable and counts in cost totals as an estimate.
    Reason: same safe over-count principle as the sibling rule; no new "unpriced" state.
20. G20 [A#12] sharing-rule validation: `askExpiryDays` is an integer 1..30; `leftoverMargin` is a percent 0..50 in steps of 5. A malformed first value (nothing valid to keep) falls back to the realm defaults, logs and alerts.
21. G21 [A#13] clamp shrinking gifts: the newest gifts shrink first, in steps of 5. A gift that would drop below 5% ends; owner and receiver are notified ("gift ended") and the clamp is audited.
22. G22 [D#3] slider max that isn't a step multiple: round down to the step (68% → 65%, $47.50 → $45). If the result is below 5% or $5, no gift is possible and "Yes" is disabled.
23. G23 [B#17] asks to a "refresh failing" account: rejected with "Not available right now".
    Reason: the account is unroutable; accepting would need a new paused-gift state.
24. G24 [B#18] ask message: optional plain text, at most 200 characters, with control characters stripped (line breaks become spaces). Longer messages are refused with 400.
25. G25 [B#20] queue reorder payload: 400 unless the order is an exact permutation of the person's current queue with "Group's spare tokens" last. No partial apply.
26. G26 [B#9] gifts on an account removed by an admin: they end. A reconnect is a new start with no gifts.
    Reason: design D17 says "removed by admin … its gifts end"; cycle-1 A16 holds.

## Accounts and tokens
27. G27 [B#1] keep-alive jitter: earlier only, uniformly 0..10% before the base interval, never later.
28. G28 [B#2] "expiring soon": checked hourly and sent once per known refresh-token expiry. A new expiry value (after a re-login) re-arms it.
29. G29 [B#3] pending disconnect: the account is unroutable at once, its gifts end and asks close at once. `/model/delete` is retried with backoff from 30 s to 15 min until it succeeds.
30. G30 [B#4] device-code login: follows RFC 8628 (`slow_down` adds 5 s to the interval; stop at `expires_in`). The app shows "The code expired, start again" (or "Sign-in was denied"). It counts toward the 3 pending logins.
31. G31 [B#7] which refresh errors mean "needs login": only `invalid_grant`, plus a GitHub 401 on the Copilot token exchange. `invalid_client`, `unauthorized_client` and everything else retry with backoff; `invalid_client` also alerts the operator.
    Reason: avoids logging out every account of a provider after a definition change.
32. G32 [B#8] `/model/update` fails after a refresh: retry with backoff from 30 s to 15 min. The account stays routable on the old token until it expires, then shows "refresh failing".
33. G33 [A#9] routine refresh: one `/model/update` call writes both `api_key` and `kc_token_expires`.
34. G34 [D#15] loopback port busy on only one address: treat it as busy and show "Port 1455 is in use by another program".

## Identity and sessions
35. G35 [C#2, D#1] signed installer URL: 5-min lifetime, and a valid session is also required. A URL past expiry, or opened without a session, is refused (401/403).
36. G36 [C#4] second-factor proof: Keycloak step-up LoA mapping, where `acr="2"` means password + OTP or WebAuthn. The gate accepts only `acr ≥ 2`; a remembered device without a fresh second factor is refused.
37. G37 [C#5] admin in 2+ groups: KPI scope "all" works; "me", "group" and every other group-scoped route answer 403 "Your account needs exactly one group".
38. G38 [C#8] Keycloak event replay: each event only triggers a re-read of that user's current memberships and status from the Keycloak admin API, so a replay is harmless.
39. G39 [C#13, D#16] missing or malformed `X-KeyConnect-App`: 426 with update info. Pre-releases are ordered by semver (1.0.0-rc.1 < 1.0.0).
40. G40 [A#11] freeing an admin seat: the gate admits the next admin only after the sync confirms the old LiteLLM user is deleted.
41. G41 [C#14] several candidate admins for a LiteLLM-side edit: "unknown admin (LiteLLM admin site)".
    Reason: design D17 names an actor only when exactly one admin request matches.
42. G42 [D#7] "Open in app" for another server: confirm "Switch to <B>?"; on yes, sign out of A (revoke) and sign in to B. One server at a time.
43. G43 [D#18] desktop sign-out while offline: forget the tokens locally, show the wizard, and retry the server-side revoke later.

## KPIs
44. G44 [C#9] cache metrics: cache share = cache_read / (input + cache_read) tokens. Cache hit rate = share of requests with cache_read > 0.
45. G45 [C#10] zero denominators: the value is null and shown as "—". This covers cost change vs a $0 previous period, success rate with 0 requests and sticky hit rate with 0 pinned turns.
46. G46 [C#11] output speed: streaming uses output_tokens / (latency − TTFT); non-streaming uses output_tokens / latency.
47. G47 [C#12] bucket placement: by request start time, in half-open [start, end) buckets.
48. G48 [C#16] "used from others": share of the person's list-price cost served by other people's accounts.
49. G49 [C#17] remaining room with several serving accounts: one figure per account, in that account's unit.
    Reason: units differ by plan type, so a sum or maximum is ambiguous.
50. G50 [C#18, D#2] KPI API latency: p95 < 500 ms for scope group, 30-day range, with 1M `request_events` rows.

## Web and desktop UI
51. G51 [D#4] SSE resume past the 14-day retention: the server sends a "resync" event and the app reloads all state.
52. G52 [D#6] typed server address: `http://` is refused; the port is kept; path and trailing slash are stripped; the host is lowercased; https is assumed when no scheme is given.
53. G53 [D#8] download page on an unsupported OS: nothing preselected; a "not available for this device" note above the full table.
54. G54 [D#10] device label: 1–64 characters; empty falls back to the OS name. A Settings edit applies at the next sign-in.
55. G55 [D#12] tray footer: "Connected · <host>" / "Reconnecting · <host>" (SSE down, polling) / "Offline · <host>" (unreachable) / "Signed out".
56. G56 [D#13] sharing line with gifts: both parts joined, e.g. "Group can use it up to 60%, Ana gets 10%".
57. G57 [D#14] new own account after a reorder: placed right after the last own account in the current order.

## Release and ops
58. G58 [D#9] health checks: interval 10 s and 3 retries, so a service that stops answering is unhealthy within 30 s.
59. G59 [D#11] weekly backup kept: the first successful dump of each ISO week (UTC).
60. G60 [C#6] `LOGIN_ERROR` burst alert: fires at ≥ 10 events in a sliding 5-minute window (9 do not).
61. G61 [C#7] alert cadence: one alert per incident plus a "resolved" alert, with no repeats. A failed webhook POST is retried up to 3 times with backoff.
62. G62 [A#10] persistent model-map reload failure: 3 retries 10 s apart, then an operator alert (reconcile drift). The next reconcile retries again.
63. G63 [A#14] rollback by more than one minor version: a startup guard exits non-zero with "rollback beyond one minor; restore the backup".

## Protocol and routing
64. G64 [A#5] cold start with redis-kc down: the LiteLLM readiness check fails until redis-kc is reachable and a first copy is loaded, so the replica gets no traffic.
    Reason: never fail open; keeps "the strategy reads only redis-kc".
65. G65 [A#6] no eligible account under the family or degraded rules: 429 `keyconnect_no_room` (`x-keyconnect-origin: gateway`) with `Retry-After` = the earliest reset among the eligible (same-family or own) accounts. A pin never crosses family.
66. G66 [A#7] first run with no accepted catalog: serve the digest's base map with the `kc_map_version` sentinel (LiteLLM boots), retry the download hourly, and alert the operator.
