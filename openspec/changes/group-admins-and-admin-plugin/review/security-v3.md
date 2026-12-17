# Security review of proposal-v3-idea.md

Four reviewers, each with a fresh context and the security-hardening skill: invite links, shared providers, Health and
the plugin, and a scan of the existing code. CodeQL is not installed and CI has no CodeQL workflow, so the scan used
Semgrep 1.189 (p/python, p/javascript, p/owasp-top-ten) with the closest CodeQL query ids.

## Existing code (Semgrep, CodeQL-equivalent ids)
- 8 findings, all false positives: constant f-strings in `SET LOCAL` (py/sql-injection), logs matching the word
  "credential", `innerHTML` behind the escaping `html` tag, `safe_return` redirects.
- Become real when the new features reuse them: `kpi/queries.py:178,183` f-string SQL (keep inputs literal / int),
  `html`/`raw()` + `innerHTML` (ban `raw(` on non-literals), exception text in logs (relies on `logscrub`).
- Mock plugin (not product code, but the pattern the product follows): `plugin.js:30` message listener has no origin or
  source check (js/missing-origin-check); `plugin_server.py:103` treats LiteLLM `proxy_admin` as a KeyConnect admin.

## Invite links (critical/high)
- I11 critical: link create/list/revoke must authorize against the target group (IDOR); links grant plain membership only.
- I1/I2: CSPRNG token (`secrets.token_urlsafe(32)`), store only SHA-256, show once.
- I3: no caller-supplied return URL; fixed Keycloak `redirect_uri`; token held server-side during login.
- I8: rate limit `/join` and accept; one generic 404 for unknown/expired/revoked/used-up.
- I9/I10: one atomic conditional `UPDATE ... RETURNING` in the membership transaction; existing members use no slot.
- I12: realm self-registration stays off by default; invite sign-up requires verified email and caps.
- I13: `expires_at` required, bounded server-side by the realm maximum; revoke effective at once.
- I4/I5/I6/I7/I18: accept is a CSRF-protected POST after an explicit Join click; token never logged (log link id);
  token removed from URL/history after first load; group name rendered as text; audit by link id.

## Shared providers (high)
- S1/S2/S10: keys and OAuth tokens never in API responses, logs, audit, LiteLLM `model_info` or browser storage;
  key input write-only (fingerprint shown).
- S3: custom `base_url` https only, no private/loopback/link-local IPs (checked at connect), no redirects, key re-entry
  when the URL changes.
- S4/S12: per-group spend and rate cap on every shared deployment; typed refusal at zero, never a silent drop; shared
  subscription OAuth accounts off unless the realm admin acknowledges the provider terms (audited).
- S5: only realm admins pause/resume shared providers, checked server-side; LiteLLM-side edits are drift (revert, alert).
- S6: explicit per-team model allow-list; a non-shared account is never callable by another group.

## Health and plugin (high)
- H1: diagnostics are enums (`unreachable`, `timeout`, `auth_failed`, `degraded`) + latency + time + correlation id;
  raw errors only in the redacted server log.
- H2: all health, request and audit values rendered as text; a test with markup payloads.
- H3/H4: accept the claim only from `window.parent` and the configured LiteLLM origin; explicit `targetOrigin`.
- H5: every plugin API call authorized against Keycloak `keyconnect-admin`, never LiteLLM `proxy_admin`; per-request
  credential; Health, Requests and Audit realm-admin only.
- H7: `frame-ancestors` = the LiteLLM origin for the plugin page only; everything else `'none'`.
- H8/H9: probe targets from config only, timeouts, concurrency cap, cached background results, never LiteLLM's
  model-calling `/health` (use liveliness/readiness).
- H10/H12: control characters neutralised and lengths capped in audit and logs; versions shown to realm admins only.

## Follow-up
- Add `.github/workflows/codeql.yml` (python, javascript-typescript, security-and-quality).
