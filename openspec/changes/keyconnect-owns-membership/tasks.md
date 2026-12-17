# Tasks

TDD for every task: write its test first (as its Verify line names), see it fail, then implement.

## 1. Data model and service

- [x] 1.1 Migration (D1, test first): alter the 0.4.0 mirror in place: `users.status` (from `enabled`), `memberships.kind` (home from `users.group_id`), `roles` (from `is_admin` with `granted_at = admin_granted_at`), partial unique indexes (one home per user, live group names), group_admin-home trigger; drop the replaced columns after the copy; report in the migrate log. Verify: L1 migration test on a populated 0.4.0 schema (ids, seat order, disabled -> suspended, many-groups user gets no home) up and down; constraint tests (second home refused, group_admin of another group refused, deleted name reusable). Done: `server/api/tests/unit/test_migration_0006.py` (5 passed: populated 0.4.0 up/down, report in the migrate log, second home, group-admin trigger, case-insensitive live names) + `test_migrations.py` round trip green. Groups with duplicate live names get " (2)" and are reported; `disabled_at` kept as `suspended_at`.
- [x] 1.2 Membership service: one call per change (group create/rename/delete, home group, ask-only add/remove, role grant/remove, suspend/restore) writing rows + audit in one transaction, then the existing effects (`identity/tenancy.py`) and `redis-kc` mirror (`identity/mirror.py`) before answering (D2). Verify: L1 per change, including last-admin guard and group-admin removal on home change. Effects failing after commit go to `membership_effects_pending`; `reconcile` retries them and re-applies key team, key block and account state from the records (D2). Lockout guards: no change may leave no active `keyconnect-admin` (role removal, suspension). Verify: L1 for the guards (last admin removes own role, suspends self) and for a LiteLLM failure after commit (route answers success, reconcile applies it). Done: `identity/membership.py` `MembershipService`; `tests/unit/sync/test_sync_membership.py` (25 passed: every change, last-admin guards, group-admin role ends on home change, LiteLLM down after commit -> pending -> reconcile, converge without pending row).
- [x] 1.3 Authorization reads the new records on every request (web, desktop, plugin, gate `/internal/authz`); remove claim and Keycloak inputs; "You need an invite to join KeyConnect" and "Your access is suspended" answers. Verify: L1 authz matrix, websec tests updated. Done: `auth.resolve` from the records (no Keycloak re-read); `tests/unit/websec/test_websec_membership.py` (9 passed: token claims ignored, desktop first sight, suspended on web/desktop/gate) + websec suites green.

## 2. Sign-in, first admin, suspension

- [x] 2.1 OIDC callback upserts `users` from `sub`, verified email and name; unverified email not stored (D3). Verify: L1 callback tests. Done: web callback and desktop first sight call `signed_in`; `test_websec_bff.py` first sign-in / unverified email / changed email / suspended sign-in (4 passed). Note: these tests were written right after the code, not before.
- [x] 2.2 `KEYCONNECT_FIRST_ADMIN_EMAIL`: grant (and restore) at first verified sign-in when no *active* admin exists (D4); preflight warning when unset on a fresh install; preflight refusal when registration is on and no SMTP is configured (D3). Verify: L1 (match, case-insensitive, unverified, active admin exists, all admins suspended), preflight tests. Done: L1 `test_sync_membership.py` first-admin tests (6 passed: match, case-insensitive, unverified, active admin exists, all suspended restored, no setting); module setting `warn_empty` (`test_resolve.py`) and `test_examples.py::test_first_admin_email_unset_warns_and_smtp_unset_refuses` (keyconnect-api warns, realm-sync requires `KEYCLOAK_SMTP_HOST`/`_FROM`; registration is always on, so SMTP is always required); `deploy.sh migrate` keeps the SMTP and first-admin settings.
- [ ] 2.3 Suspension: keys blocked, accounts paused, ties ended, KeyConnect sessions deleted, desktop offline sessions deleted through `kc-sessions`, gate refused; restore (D5). Verify: L2 on slot 1 (key 401 within 60 s on 2 replicas, desktop signed out).
- [x] 2.4 Seats from `roles` by `granted_at` (D7). Verify: existing seat tests on the new source. Done: `seats.active_admins` orders `roles.granted_at`; `test_sync_seats.py` (4 passed incl. suspended admin frees its seat).

## 3. Remove the Keycloak membership path

- [ ] 3.1 Remove `/internal/keycloak-events`, the Keycloak group/role reads in `identity/keycloak.py` and `sync.py`, the Keycloak part of the 5-minute loop (reconcile keeps its loop), `kc-sync` settings (D9). Verify: no import of the removed modules; L1 green.
- [x] 3.2 Remove the `keyconnect-events` SPI from `ops/keycloak` and the image build check. Verify: image builds; release-deployment test updated. Done: `ops/keycloak/spi` and the Dockerfile `spi` stage removed; `tests/release/test_release_keycloak_image.py` (3 passed: no listener, builder stage builds, release order); L2 `test_release_keycloak_events.py` removed.
- [ ] 3.3 Realm export: drop `keyconnect-admin`, `keyconnect-group-admin`, `kc-sync` and its roles from the file AND delete them in the running realm through a one-time realm-sync cleanup step (realm-sync is `no-delete`, D9); registration on with `verifyEmail` and SMTP settings (`KEYCLOAK_SMTP_*`); existing users get `emailVerified=true` once; `kc-sessions` = `manage-users` + `view-users`. Verify: `test_release_realm.py`, realm-sync idempotence test, L2 upgrade of a 0.4.0 realm shows the roles and `kc-sync` gone and an existing user signs in without a verify-email step.
- [ ] 3.4 Edge and deploy: remove the `kcadmin` host, its certificate, gate rule, `KC_HOSTNAME_ADMIN` and the Keycloak admin hostname setting; keep `/auth/admin` blocked; deploy examples and verify checks updated. Verify: `ops/deploy` tests, deploy examples (CI legs).

## 4. Import and docs

- [ ] 4.1 Upgrade test (D8, test first): a 0.4.0 stack with groups, home groups, ask-only members, two admins (seat order), a disabled user and a user in two groups, upgraded with `deploy.sh upgrade`: everyone keeps their access, seat order is unchanged, the disabled user is suspended, the two-group user sees "You need an invite"; then the documented rollback restores 0.4.0. Verify: L2 on a slot stack.
- [ ] 4.2 Docs: deploy (two hosts, first admin email, Keycloak console only internal, break-glass), first-admin, admins (people and groups in the plugin), members (sign up, "ask for an invite link"), upgrade notes. Verify: docs gates (`ops/docs-impact.py`, `tests/release/test_docs_site.py`).
- [ ] 4.3 Release notes and upgrade guide: stop Keycloak edits and wait 5 minutes before upgrading; SMTP is now required; disabling a user in Keycloak no longer blocks their keys (suspend in the plugin); rollback steps. BREAKING (Keycloak roles and groups no longer read; kcadmin host removed; import on upgrade; rollback note). Verify: CHANGELOG entry.

## 5. Integration

- [ ] 5.0 L3 first admin (test first): fresh stack with `KEYCONNECT_FIRST_ADMIN_EMAIL`, that person signs up and lands on the plugin's "Welcome to KeyConnect"; another email signing up sees "You need an invite to join KeyConnect"; a suspended person sees "Your access is suspended". Verify: Playwright on slot 1.
- [ ] 5.1 Full L2 and conformance on slot 1, then slot down and leftovers cleaned. Verify: green run.

## Workflow follow-up

- Archive this change before `group-admins-and-admin-plugin` (it modifies eight of the same requirements as a superset; see its tasks).
