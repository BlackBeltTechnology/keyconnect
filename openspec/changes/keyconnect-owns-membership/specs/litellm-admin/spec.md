# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Three hosts`
- TO: `### Requirement: Two hosts`

- FROM: `### Requirement: Auth gate only on the admin hosts`
- TO: `### Requirement: Auth gate only on the LiteLLM admin host`

- FROM: `### Requirement: Sharing rules stored as one group attribute`
- TO: `### Requirement: Sharing rules stored per group by KeyConnect`

## MODIFIED Requirements

### Requirement: Two hosts
The edge SHALL serve two hosts:
- `<domain>`: web client, `/api`, `/auth`, `/v1`;
- the LiteLLM admin host (default `gateway.<domain>`): the LiteLLM admin site.

Keycloak's own admin console SHALL NOT be published on any host. The edge's path matchers SHALL be segment-exact (for example `/api/*`), whatever proxy implements the edge.

#### Scenario: Keycloak admin console only on its host
- **WHEN** a browser requests `https://keyconnect.example.com/auth/admin/` or `https://kcadmin.keyconnect.example.com/`
- **THEN** the edge blocks it and Keycloak's admin console is reachable only from the internal network

#### Scenario: Segment-exact matcher
- **WHEN** a client requests `https://keyconnect.example.com/apix/status`
- **THEN** the request is not handled by the `/api/*` route

### Requirement: Auth gate only on the LiteLLM admin host
The edge's auth check against keyconnect-api `/internal/authz` SHALL apply only to the LiteLLM admin host. On `<domain>`, `/v1` MUST NOT pass through keyconnect-api except `GET /v1/models` and `GET /v1/models/{id}`; model requests are authenticated by LiteLLM virtual keys. Route classes for `<domain>` are defined by `web-security`.

#### Scenario: Inference while keyconnect-api is down
- **WHEN** keyconnect-api is stopped and a client sends `POST /v1/responses` with a valid API key to `<domain>`
- **THEN** the request reaches LiteLLM without a call to `/internal/authz`

### Requirement: Admin hosts need an admin session
The auth gate SHALL authenticate admins on `gateway.<domain>` through the OIDC client `kc-gate`
and issue a host-scoped session only to a user with KeyConnect's `keyconnect-admin` role, a second check within the
period (web-security "Admins confirm a second check once per period") and a sign-in within `max_age` 12 hours. An
admin with no second check set up SHALL get Keycloak's required action to set up a passkey or an authenticator app.

#### Scenario: Member is refused
- **WHEN** a member without the `keyconnect-admin` role opens `https://gateway.keyconnect.example.com`
- **THEN** the auth gate refuses access and no admin site page is shown

#### Scenario: Sign-in older than 12 hours
- **WHEN** an admin's last Keycloak sign-in was 13 hours ago and they open `https://gateway.keyconnect.example.com`
- **THEN** the gate sends them to Keycloak to sign in again (passkey or password; a code only when their last second check is older than the period)

#### Scenario: Admin without a second factor
- **WHEN** a `keyconnect-admin` user with no passkey and no authenticator app signs in at the gate
- **THEN** Keycloak asks them to set up a passkey or an authenticator app before the gate issues a session

### Requirement: Gate session lifetime and re-check
The auth gate session SHALL last at most 8 hours, and `/internal/authz` SHALL re-check the KeyConnect `keyconnect-admin` role, the user's status and the session against KeyConnect's records on every request.

#### Scenario: Gate session expires
- **WHEN** an admin's gate session was issued 8 hours and 1 minute ago
- **THEN** the next request to `gateway.<domain>` is sent to sign in again

#### Scenario: Role removed during a session
- **WHEN** an admin's `keyconnect-admin` role is removed in the plugin while their gate session is 1 hour old
- **THEN** the next request to `gateway.<domain>` is refused by `/internal/authz`

### Requirement: Break-glass and bootstrap access
The first Keycloak admin SHALL be created with `kc.sh bootstrap-admin`. The live LiteLLM SHALL refuse the master key (LiteLLM's environment-credential login) as a UI sign-in: its config sets `general_settings.disable_env_credential_login: true` as a YAML boolean, so LiteLLM's "Environment-credential login is enabled" warning does not appear. For break-glass, the LiteLLM UI SHALL NOT be published. The image SHALL ship a break-glass config identical to the live one except that this login is on; an operator starts a temporary second LiteLLM from it on the same database, published on the server's loopback only, and reaches it through an SSH tunnel. The live proxy is not restarted for it. Only the edge's entry points, as the setup publishes them, SHALL be reachable from outside. Both procedures SHALL be documented in `docs/deploy.md`.

#### Scenario: Keycloak unavailable
- **WHEN** Keycloak is down and an operator starts the break-glass instance and opens an SSH tunnel to its loopback port
- **THEN** the operator can sign in to the LiteLLM UI with the master key through the tunnel

#### Scenario: Master key refused by the live LiteLLM
- **WHEN** anyone sends the master key to the live LiteLLM's UI login, even from inside the internal network
- **THEN** LiteLLM refuses it, and LiteLLM's deployment health shows no environment-credential warning

#### Scenario: Published ports
- **WHEN** the published ports of the running stack are listed
- **THEN** only the edge's ports are published and no LiteLLM port is

### Requirement: Only admins are LiteLLM users
Only KeyConnect `keyconnect-admin` users SHALL exist as LiteLLM internal users, with role `proxy_admin`, created and removed by KeyConnect when the role changes. Members MUST NOT be LiteLLM users; their API keys are LiteLLM team keys (team = group) carrying `kc_user` metadata (see `identity`).

#### Scenario: Member creates a key
- **WHEN** a member creates an API key
- **THEN** LiteLLM has a team key for the member's group with `kc_user` set to the member and no LiteLLM user for the member

#### Scenario: Admin role removed
- **WHEN** the `keyconnect-admin` role is removed from a user in the plugin
- **THEN** that user's LiteLLM internal user is removed

### Requirement: At most 5 admins
KeyConnect SHALL stay within LiteLLM's 5 free SSO users. The gate SHALL refuse `gateway.<domain>` to admins beyond the first 5, ordered by admin grant time, with "LiteLLM admin seats are full", so LiteLLM never auto-creates a 6th user; KeyConnect SHALL NOT create one and SHALL log it. The 6th admin SHALL keep the KeyConnect admin role, including the All groups metrics scope. When a seat frees, the gate SHALL admit the next admin only after KeyConnect confirms the old LiteLLM user is deleted.

#### Scenario: Sixth admin
- **WHEN** 5 admins exist and a 6th user is given the `keyconnect-admin` role
- **THEN** the gate refuses the 6th user at `gateway.<domain>` with "LiteLLM admin seats are full" and LiteLLM creates no user for them
- **AND** the refusal is logged
- **AND** the 6th user still sees the All groups metrics scope in the web client

#### Scenario: Seat freed
- **WHEN** one of the first 5 admins loses the `keyconnect-admin` role while a 6th admin waits
- **THEN** the gate keeps refusing the 6th admin until KeyConnect confirms the old LiteLLM user is deleted, then admits them, and LiteLLM never holds 6 users

### Requirement: Sharing rules stored per group by KeyConnect
Sharing rules SHALL be stored by KeyConnect per group as JSON `{highestLimit, defaultLimit, biggestGift, leftoverMargin, askExpiryDays, providerHighestLimit, sortKeys, spareOrder, spareMovable}`, where `providerHighestLimit` maps a provider to a percent, `sortKeys` lists the sort keys the group may use, `spareOrder` is the group's spare order and `spareMovable` (default true) lets members move the spare tokens in their queue. Realm defaults SHALL come from KeyConnect configuration in git. Realm admins SHALL edit them in the plugin; group admins SHALL edit only `defaultLimit` and `spareOrder` of their group. KeyConnect SHALL NOT read them from Keycloak.

#### Scenario: Group overrides the default
- **WHEN** the configured default highest limit is 80 and group "platform" has `highestLimit` 70
- **THEN** owners in "platform" can set at most 70% and owners in other groups at most 80%

#### Scenario: Default applies without a value
- **WHEN** a group's rules have no `biggestGift` and the configured default is 50
- **THEN** a gift in that group can be at most 50%

#### Scenario: Rule change is picked up
- **WHEN** a realm admin changes a group's `askExpiryDays` in the plugin
- **THEN** KeyConnect applies the new value at once without a restart

#### Scenario: Default spare order
- **WHEN** a group's rules have no `spareOrder`
- **THEN** the realm default spare order applies: `reset` earliest first, then `headroom` most first

#### Scenario: Spare tokens movable by default
- **WHEN** a group's rules have no `spareMovable`
- **THEN** its members may move the group's spare tokens in their queue

#### Scenario: Group admin edits a bound
- **WHEN** group admin Ana submits a `biggestGift` change for "platform"
- **THEN** the server answers 403 and the attribute is unchanged

### Requirement: Sharing rules validation
Sharing rule percents SHALL be integers and multiples of 5, with 10 <= highestLimit <= 100, defaultLimit <= highestLimit and 5 <= biggestGift <= highestLimit. `askExpiryDays` SHALL be an integer 1..30 and `leftoverMargin` a percent 0..50 in steps of 5. `sortKeys` SHALL be a non-empty subset of `reset`, `headroom`, `planType`, `provider`, `capacity`, `owner`; `spareOrder` SHALL be 1 to 6 distinct entries, each a key in `sortKeys` with a direction or, for `planType`, `provider` and `owner`, a rank list. A write with a malformed value MUST be refused with the field and the allowed range, and the stored rules stay unchanged. Rules found malformed at upgrade (membership) SHALL be replaced by the group's last valid rules from the 0.4.0 mirror, or the realm defaults when none exist, logged, and raise an operator alert.

#### Scenario: Malformed attribute
- **WHEN** a realm admin saves `highestLimit` 73 for "platform"
- **THEN** the write is refused with "Use a multiple of 5 between 10 and 100" and the stored rules are unchanged

#### Scenario: Default above the highest limit
- **WHEN** a group sets `defaultLimit` 80 and `highestLimit` 70
- **THEN** the value is rejected and the last valid rules stay in force

#### Scenario: Ask expiry out of range
- **WHEN** a write sets `askExpiryDays` to 31 while the stored value is 7
- **THEN** the write is refused and 7 stays, while 30 would be accepted

#### Scenario: Leftover margin not a step
- **WHEN** a group sets `leftoverMargin` to 12
- **THEN** the value is rejected and the last valid margin stays in force

#### Scenario: Malformed first value
- **WHEN** the upgrade migration finds `highestLimit` 73 in a group's old rules and its last valid `highestLimit` was 70
- **THEN** the group keeps 70 (realm defaults only when no valid rules exist), and KeyConnect logs the error and raises an operator alert

#### Scenario: Spare order uses a key not allowed
- **WHEN** a group's `sortKeys` is `["reset", "headroom"]` and its `spareOrder` names `provider`
- **THEN** the write is refused and the stored spare order stays

#### Scenario: Allowed keys narrowed
- **WHEN** a realm admin removes `planType` from a group's `sortKeys` while its `spareOrder` starts with `planType`
- **THEN** the plugin refuses the save with "The group's spare order uses planType" until the order is changed

### Requirement: Admin audit sources
The admin audit trail SHALL consist of the git history of deployment configuration and KeyConnect's append-only `audit_events` table recording every key action, gift change, membership, role, group and rule change, and reconcile correction (see `web-security`). Reconcile events SHALL name the actor, best effort, from a `gateway.<domain>` auth gate access log entry within 2 minutes of the edit, else "unknown admin (LiteLLM admin site)".

#### Scenario: Tracing a sharing rule change
- **WHEN** an auditor asks who changed group "platform"'s highest limit
- **THEN** `audit_events` shows the admin, the time, the source and the old and new value

#### Scenario: Unmatched LiteLLM edit
- **WHEN** reconcile restores a key limit and no admin request in the auth gate access log falls within 2 minutes of the edit
- **THEN** the audit event's actor is "unknown admin (LiteLLM admin site)"

## REMOVED Requirements

### Requirement: Keycloak admin console for admins
**Reason**: People, groups and roles are managed in KeyConnect; Keycloak's admin console is not published.
**Migration**: Admins use the plugin's People and Groups pages; operators reach Keycloak's console from the internal network.

### Requirement: People and groups are managed in Keycloak
**Reason**: Superseded by membership: KeyConnect owns people, groups and roles.
**Migration**: The one-time import copies existing groups, memberships, roles and rules.
