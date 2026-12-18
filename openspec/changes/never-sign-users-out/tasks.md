# Tasks

TDD: every task writes its test first and sees it fail before the fix.

## 1. Investigation

- [x] 1.1 Every desktop sign-out path, every server-side end of an offline session, every automatic provider disconnect and the provider refresh timing, with file:line evidence. Verify: findings tables in `proposal.md`.

## 2. Desktop: sign out only when the session is gone

- [ ] 2.1 `oidc.rs`: only `invalid_grant` is `Refused`; other 400/401 and non-JSON bodies are `Network`. Test first (wiremock token endpoint: `invalid_grant`, `invalid_client`, 401 HTML page, 503). Verify: `cargo test --test session`.
- [ ] 2.2 `tokens.rs`: wall-clock expiry next to the monotonic one; `renew(rejected)` and `refresh_now()`. Test first (an expired wall-clock deadline refreshes; concurrent renews refresh once). Verify: `cargo test`.
- [ ] 2.3 `api/mod.rs` + `events.rs`: a 401 renews once and repeats; `invalid_grant` -> `SignedOut`; a second 401 is transient. Tests first (call, stream, poll and `/me` after `session.revoked`, each with refresh ok / `invalid_grant`). Verify: `cargo test --test flows --test api_client`.
- [ ] 2.4 `shell.rs`: `forget_session` comment and behaviour follow 2.3 (no revoke of a live session).
- [ ] 2.5 `keepalive.rs` (pure `due` rule, 12 h, hourly check) + shell task refreshing every remembered account at start and when due; `invalid_grant` marks "Sign in". Test first for the rule. Verify: `cargo test --test rules`.
- [ ] 2.6 Start retry: keychain unreadable or server unreachable without remembered values retries 5 s doubling to 5 min; footer "Reconnecting…"; keychain notice text. Test first for the backoff rule and the notice (view test). Verify: `cargo test`, `npm run test:ui --prefix client`.
- [ ] 2.7 `cargo clippy --all-targets -- -D warnings`, `cargo fmt --check`.

## 3. Realm

- [ ] 3.1 `offlineSessionIdleTimeout` 7776000, `offlineSessionMaxLifespanEnabled` false in `ops/keycloak/realm/keyconnect-realm.json` and the realm-sync copy. Test first: `server/api/tests/unit/test_release_realm.py`; L2 `test_websec_stack.py`, `test_sync_realm.py`. Verify: `uv run pytest server/api/tests/unit/test_release_realm.py`.

## 4. Server: no automatic disconnect

- [ ] 4.1 Reconcile: a missing deployment after an ok write is recreated and paused by an admin, never "removed". Test first (unit, fake LiteLLM). Verify: `uv run pytest server`.
- [ ] 4.2 Keep-alive continues for a suspended owner. Test first (schedule/runner unit). Verify: `uv run pytest server`.
- [ ] 4.3 Pin: a long run of 503 refreshes stays "refresh failing", never "needs login"; disconnect is reached only from the owner and group admin routes; no migration deletes accounts. Verify: `uv run pytest server`.

## 5. L2 on a test stack

- [ ] 5.1 `tests/integration/test_desktop_never_signs_out.py`: a desktop session made before a Keycloak restart and before `deploy.sh upgrade` still refreshes and calls `/api/app/me`; its offline session id is unchanged. Verify: slot 5, `KC_STACK_UP=1 uv run pytest tests/integration/test_desktop_never_signs_out.py`, then the realm value checks.

## 6. Specs, docs, records

- [ ] 6.1 Docs: `docs/members/desktop-app.md` (when the app asks to sign in), `docs/deploy.md` (offline sessions across upgrade/restore). Verify: `ops/docs-impact.py` exits 0, `uv run pytest tests/release/test_docs_site.py`.
- [ ] 6.2 `AGENTS.md` rows for every changed file. `openspec validate never-sign-users-out --strict`.

## 7. Waits for the user

- [ ] 7.1 Decide refresh-token rotation (design, Open Questions): keep "Revoke refresh token" (rare sign-outs after a lost refresh answer, a failed keychain write or a Keycloak restore) or turn it off realm-wide.
