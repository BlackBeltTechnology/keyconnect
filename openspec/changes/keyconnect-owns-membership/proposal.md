# Proposal

## Why

Groups, roles, home groups and sharing rules live in Keycloak today. KeyConnect copies them through an event listener
and a 5-minute sync, and admins edit them in the Keycloak admin console. Authorization therefore depends on data
outside KeyConnect's business logic: a Keycloak admin can grant `keyconnect-admin`, a lost event leaves KeyConnect
stale for up to 5 minutes, KeyConnect holds Keycloak admin rights, and two more hosts and an SPI jar have to be
deployed. Keycloak should only answer "who is this person", and KeyConnect should decide everything else.

## What Changes

- **Keycloak authenticates only.** Sign-in (password, passkey, email verification, optional company login through
  Keycloak identity providers), sessions and logout stay in Keycloak. KeyConnect reads nothing else from it. Its one
  narrow service account (`kc-sessions`) deletes a user's sessions and, when an admin adds a person, creates that
  Keycloak user with a temporary password; it writes no group, role or attribute.
- **KeyConnect owns users, groups and roles.** KeyConnect's existing Postgres mirror becomes the source (one
  migration, no Keycloak read at upgrade): users (keyed by Keycloak's subject id, with active or suspended status),
  groups, memberships (home or ask-only), roles (`keyconnect-admin`, `keyconnect-group-admin` of one group) and sharing
  rules per group. keyconnect-api checks them on every request; nothing comes from token claims.
- **Realm admins manage people and groups in the plugin**: create, rename and delete groups, set a person's home
  group, add and remove ask-only memberships, grant and remove the admin and group-admin roles, suspend and restore
  a person. Every write is audited.
- **Joining needs an admin or an invite.** A realm admin adds a person with email and a temporary password, or the
  person joins through a group's invite link or email invite (group-administration). Keycloak self-registration is on,
  with verified email, so invitees can create an account. A person who signs up without either sees "You need an
  invite to join KeyConnect" and has no access; admins never see a waiting list.
- **First admin from configuration.** `KEYCONNECT_FIRST_ADMIN_EMAIL`: when no active admin exists, the first verified
  sign-in with that email gets the admin role, audited. Mail (SMTP) is required for verified sign-up.
- **BREAKING:** the Keycloak event listener SPI (`keyconnect-events`), the 5-minute Keycloak membership sync, the
  `keyconnect-admin` and `keyconnect-group-admin` realm roles, the group attributes `keyconnect.homeGroup` and
  `keyconnect.sharing`, the `kc-sync` service account, and the Keycloak admin host (`kcadmin.<domain>`) are removed.
  The edge serves two hosts: `<domain>` and the LiteLLM admin host.
- **Upgrade by one database migration.** KeyConnect's 0.4.0 Postgres mirror already holds every group, membership,
  home group, admin and rule; the migration turns it into the source in place, with no Keycloak read (a read could be
  skipped and lock everyone out).
- **Unchanged:** groups stay mirrored to LiteLLM teams (now from KeyConnect's tables), members are still not LiteLLM
  users, at most 5 admins get LiteLLM admin seats, `redis-kc` still carries membership to the routing strategy.

## Capabilities

### New Capabilities
- `membership`: KeyConnect-owned users, groups, memberships and roles; first sign-in, joining by invite, suspension,
  the first admin, and the one-time import.

### Modified Capabilities
- `identity`: Keycloak is sign-in only; groups and roles come from KeyConnect's tables; event listener, sync and the
  Keycloak management role are removed.
- `litellm-admin`: sharing rules are stored by KeyConnect; the Keycloak admin host and console are removed; seats
  follow KeyConnect's admin role.
- `release-deployment`: no event listener jar, two hosts, no Keycloak admin hostname, no admin role in the realm export.
- `server-configuration`: only the LiteLLM admin hostname is a setting; the first admin email is added.
- `edge-route-contract`: the gate guards only the LiteLLM admin host.
- `web-security`: authorization from KeyConnect's tables; sessions end on suspension; audit sources.
- `share-requests`: group change wording follows KeyConnect memberships.

## Impact

- **keyconnect-api** (`server/api`): new tables and migration; `identity/` loses the Keycloak sync, event route and
  Keycloak admin client (kept: the narrow session client for devices); new membership service (the plugin routes calling it are in `group-admins-and-admin-plugin`);
  `/internal/keycloak-events` removed; authorization reads the new tables.
- **Keycloak** (`ops/keycloak`): the `spi/` event listener is removed; the realm export drops the KeyConnect roles,
  the `kc-sync` client and its admin rights, and turns on registration with verified email.
- **Edge and deploy** (`ops/`, `docs/deploy/`): the Keycloak admin host and its certificate, gate rule and hostname
  setting are removed; `/auth/admin` stays blocked on `<domain>`. Operators reach Keycloak's own admin console only
  from the internal network (as break-glass).
- **Gateway plugin:** unchanged; `redis-kc` is fed by the new membership service.
- **Ships together with `group-admins-and-admin-plugin` in one release.** This change removes managing people in
  Keycloak; the plugin pages that replace it (People, Groups, Add people, first run, invite links) are specified there.
  Neither change may be released alone: this one alone leaves no way to manage people, that one needs these records.
  Order of work: this change's records, service and migration first, then the plugin; one release, one upgrade.

## Discipline Skills

`security-hardening`, `doubt-driven-review`, `observability-instrumentation`, `systematic-debugging`
