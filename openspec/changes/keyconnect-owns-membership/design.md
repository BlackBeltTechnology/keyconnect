# Design

## Context

See proposal.md for why. Today `server/api/src/keyconnect_api/identity/` holds a Keycloak admin client (`kc-sync`),
a 5-minute sync, an event route fed by the `keyconnect-events` SPI, a Postgres membership store and the `redis-kc`
mirror. The store is already what authorization reads on each request; only its source changes. LiteLLM teams,
keys, seats and reconcile (`litellm_admin/`) read the store and stay as they are.

LiteLLM cannot hold this model on its free licence: team admins, organizations and SSO beyond 5 users are
Enterprise features (`docs/research/litellm.md` §1.4), so groups stay KeyConnect tables mirrored to LiteLLM teams.

## Goals / Non-Goals

**Goals:**
- Keycloak is used only through OIDC (sign-in, sessions, logout) plus one narrow admin call for the user's own
  sessions.
- Every authorization input (user status, group, membership kind, role, rules) is a KeyConnect row, changed only
  through audited keyconnect-api routes.
- Membership changes reach `redis-kc` in the same request that commits them.

**Non-Goals:**
- Managing Keycloak accounts (passwords, email, identity providers): Keycloak's own account pages and operators.
- Nested groups, organizations, per-group custom roles.

## Decisions

### D1. Tables: the existing mirror becomes the source
The 0.4.0 Postgres mirror (`db/models.py`: `users`, `groups`, `memberships`, `group_sharing_rules`) already holds every
group, membership, home group, admin flag and rule; authorization reads it today. It is altered in place by one Alembic
migration, so the upgrade needs no Keycloak read (see D8). Ids are kept, so LiteLLM teams (`litellm_team_id`), keys,
accounts and audit rows still match.
- `users` (id = Keycloak `sub`, kept): add `status active|suspended` (from `enabled`: false -> `suspended`, so 0.4.0
  leavers stay blocked; `disabled_at` is kept as `suspended_at`, the accounts keep-alive window reads it); `email` stored
  only when verified; `group_state`/`group_id` replaced by the home membership;
  `is_admin`/`admin_granted_at` move to `roles`; `enabled`/`disabled_at` dropped after the copy.
- `groups` (id kept, `String(64)`: Keycloak ids for imported groups, a new uuid string for groups made in KeyConnect):
  `path`/`parent_id` dropped; `name` unique among live groups only (partial unique index `WHERE deleted_at IS NULL`, so a
  deleted group's name can be reused; case-insensitive). 0.4.0 live groups with the same name (two subgroups named
  `infra`) get " (2)", " (3)" in creation order at the migration and are named in the report. 0.4.0 subgroups (`/platform/infra`) are already flat rows with their own id and
  name; they stay separate groups named by their last path segment, `parent_id` is not used.
- `memberships`: add `kind home|ask_only`; at most one `home` per user (partial unique index). Filled from
  `users.group_id` (home) and the other rows (ask-only).
- `roles(user_id, role keyconnect-admin|keyconnect-group-admin, group_id null|id, granted_by, granted_at)`, role names
  as in the specs. Filled from `users.is_admin` with `granted_at = admin_granted_at` (seat order kept, D7, D8). `keyconnect-group-admin` requires `group_id` = the user's home group (checked in
  the write and by a trigger).
- `group_sharing_rules` keeps its name and JSON (`raw`/`valid` kept for the import report).
- Users who never signed in have no `users` row in 0.4.0 either; nothing changes for them.
- **Why not Keycloak groups with a read-only sync:** that keeps two writers (Keycloak console and KeyConnect) and the
  event path; the user asked for Keycloak to be authentication only.

### D2. Writes go through one membership service
- Every change (group create/rename/delete, home group, ask-only, role, suspend/restore, invite accept) is one
  service call that, in one transaction, writes the rows and the audit event, then after commit runs the existing
  effects (`tenancy.py`: keys move/block/unblock, ties end, accounts move/pause) and updates `redis-kc`
  (`mirror.py`). This replaces `Sync.user()` re-reading Keycloak; the effects code is reused.
- **Effects that fail after commit** (LiteLLM down, redis-kc down): the route still answers success (the record is
  the truth), the failed effect is written to `membership_effects_pending` and retried by the existing 5-minute
  `reconcile` loop, which already compares LiteLLM keys and teams with KeyConnect's records; it now also re-applies
  key team, key block and account state from the records. Until then authorization is already correct, because every
  request reads the records (and `redis-kc` is rewritten from them on the next attempt).
- **Lockout guards:** the service refuses any change that would leave no active `keyconnect-admin` (removing the last
  admin's role, suspending the last admin, deleting the last admin's only group does not touch roles). Recovery when
  every admin is gone or suspended: `KEYCONNECT_FIRST_ADMIN_EMAIL` applies when no *active* admin exists (D4).
- Rate limits and authorization (admin for realm writes, group admin for own-group writes) run before the call.
- Operator and stack-test seam: `python -m keyconnect_api.jobs membership <op>` inside a keyconnect-api container
  runs the same service calls (actor and source `cli`, audited). It needs shell access to the container, which
  already holds the database and LiteLLM credentials, so it opens no new door; the L2 suites set up people and
  groups through it.

### D3. First sign-in and joining
- At the OIDC callback, keyconnect-api upserts `users`. A user with no home group gets a session with no group:
  every group-scoped route answers 403 "You need an invite to join KeyConnect. Ask a group admin for an invite link."
  and the web client shows that page with the pending invites, if any. Such users are not listed in the plugin: every
  new person is added by a realm admin or joins through a group's invite, so there is no waiting list to manage.
- Keycloak registration is on with `verifyEmail`, which needs mail: `deploy.sh` preflight refuses the upgrade before
  anything changes when no SMTP server is configured (`KEYCLOAK_SMTP_*` settings, applied by realm-sync), naming the
  setting (realm-sync settings `KEYCLOAK_SMTP_HOST` and `KEYCLOAK_SMTP_FROM` are required; registration is always on, so
  `check` refuses without them). `KEYCONNECT_FIRST_ADMIN_EMAIL` left empty is a `check` warning (module setting
  `warn_empty`). Users who exist at upgrade keep working: the cleanup step sets `emailVerified=true` once on users who exist
  before registration is turned on (they were vetted by the 0.4.0 admins), so no new verify-email action locks them
  out; registration is switched on after that step, so no sign-up is marked verified by it. Unverified email after that: KeyConnect stores no email
  and the user cannot be found by email (no invite by email lookup, no first-admin match).
- **Why registration on is safe:** a Keycloak account grants nothing in KeyConnect without a membership; invite
  links (group-administration) and admins grant memberships.

### D4. First admin
- `KEYCONNECT_FIRST_ADMIN_EMAIL`: at sign-in, if no *active* `keyconnect-admin` exists (none, or all suspended), and
  the verified email equals the setting (case-insensitive), grant `keyconnect-admin` (and restore that person if
  suspended) with `granted_by = 'config'` and audit it. While an active admin exists the setting does nothing. A person
  created by an admin with a temporary password has a verified email (D6), so the first admin can also be created by
  an operator in the Keycloak console with "email verified" set. Rejected: first user to sign in (race), CLI only (extra step).

### D5. Suspension replaces Keycloak disable
- `users.status = suspended`: keys blocked (`/key/block`), own accounts paused, ties ended, web and desktop sessions
  ended (KeyConnect sessions deleted, desktop offline sessions deleted through the narrow Keycloak client), gate
  refused. Restore unblocks keys and resumes accounts as today's "back in one group".
- The person can still sign in to Keycloak and sees "Your access is suspended".

### D6. Keycloak access that remains
- OIDC clients `kc-web`, `kc-app`, `kc-gate`, `litellm-admin` unchanged.
- Service account `kc-sessions` keeps only `manage-users` + `view-users`, used to delete a user's offline sessions
  (signed-in devices and suspension) and, for the plugin's "Add people" and "Set a temporary password", to create a
  user with a verified email and set a temporary password (`temporary: true`, so Keycloak makes them choose their own
  at the first sign-in). Nothing else. `kc-sync` and its roles are removed. Back-channel logout stays.
- Keycloak's own admin console is not published; operators reach it from the internal network (break-glass).

### D7. LiteLLM seats
- Seats (`seats.py`) take the first 5 `admin` role rows by `granted_at` instead of Keycloak role grant time.
  Unchanged otherwise.

### D8. Upgrade: a database migration, no Keycloak read
- The 0.4.0 mirror is current (event listener plus 5-minute sync), so the Alembic migration of D1 is the import: it
  runs in the existing `migrate` one-shot, needs only the database, and is idempotent. Changes made in Keycloak in the
  last 5 minutes before the upgrade may be missing (the event listener usually delivers them at once); the upgrade
  guide says: stop editing people in Keycloak, wait 5 minutes, upgrade.
- Rules: `group_sharing_rules.rules` already holds each group's last valid rules (0.4.0 kept them when an attribute
  was malformed), so they are kept as they are; realm defaults only for a group with no valid rules.
- Group admins: 0.4.0 has no group admin role, so there is nothing to carry; the role starts empty.
- Seats: `roles.granted_at` = `admin_granted_at`, or the migration time for a NULL, ordered by (`granted_at`, user
  id) as 0.4.0's `seats.py` does; suspended admins hold no seat (as disabled ones held none).
- Users in several groups without a home group get none (they see "You need an invite"; admins fix them in the
  plugin). The migration prints a report (people without a home group, groups with invalid rules, disabled users now
  suspended) to the `migrate` log.
- Rejected: reading Keycloak at upgrade (needs `kc-sync` credentials in the migrate job, ordering against realm-sync,
  and silently skips when the setting is gone: the review found it would lock everyone out).

### D9. Removed (from KeyConnect; Keycloak objects removed explicitly)
- realm-sync runs with `no-delete` for roles and clients, so removing them from the realm file is not enough: the
  realm-sync module first runs `realm-cleanup` (a keyconnect-api image job, `identity/realm_cleanup.py`), which deletes `keyconnect-admin`, `keyconnect-group-admin` and the `kc-sync` client by name
  through a one-time cleanup step (idempotent, logged), after the migration has copied the role holders.
- SPI `ops/keycloak/spi/keyconnect-events`, `/internal/keycloak-events`, `identity/keycloak.py` (group reads),
  `Sync.groups/user/full` Keycloak paths, `run_forever` Keycloak loop (reconcile keeps its own 5-minute loop),
  `kcadmin` host, `KC_HOSTNAME_ADMIN`, the Keycloak admin hostname setting.

## Risks / Trade-offs

- [Admins lose the Keycloak console for people and groups] → the plugin's People and Groups pages cover it; Keycloak
  account settings (password reset, passkeys) stay self-service.
- [Open registration creates unused Keycloak accounts] → harmless (no access); an optional operator job can delete
  never-joined accounts older than 30 days later.
- [Import leaves users without a home group] → the import report names them; a group admin invites them like anyone
  else.
- [Email change in Keycloak] → `sub` is the key; KeyConnect updates the stored email at next sign-in.

## Migration Plan

1. Operator stops people and group edits in Keycloak and waits 5 minutes (one 0.4.0 sync), as the upgrade guide says.
2. Deploy: the `migrate` one-shot runs the D1 migration (no Keycloak access); keyconnect-api starts reading the records;
   the event listener and sync are off.
3. realm-sync applies the new realm file (registration on with SMTP, `kc-sessions` narrowed, `emailVerified` set on
   existing users) and the one-time cleanup deletes the old roles and `kc-sync`.
4. Edge drops the `kcadmin` host.

Rollback (documented in the upgrade notes): restore the pre-upgrade backup (docs/deploy.md section 7; it holds the
KeyConnect, LiteLLM and Keycloak databases; the `keyconnect` database is recreated empty first because a `--clean`
restore cannot drop the tables this release added, so the realm, its roles with their holders, `kc-sync` and the event listener
come back as they were), then run the 0.4.0 images. Everything done after the upgrade is lost: people and group changes
in KeyConnect, and Keycloak accounts, passwords and sign-ups made since. The upgrade notes say so. A realm-sync re-run
is not part of the rollback (re-creating deleted roles would leave them without holders).

## Open Questions

- None blocking. Later: deleting never-joined Keycloak accounts.
