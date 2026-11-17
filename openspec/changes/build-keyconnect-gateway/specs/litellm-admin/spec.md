# litellm-admin Specification

## Purpose
Defines administration of KeyConnect: LiteLLM's own admin site is the only admin interface, on its own subdomain, for admins only, unlinked from KeyConnect; the auth gate in front of every host; where each admin job lives; and how KeyConnect reconciles the data it owns in LiteLLM.

## ADDED Requirements

### Requirement: KeyConnect has no admin pages and no admin links
The web client and the desktop app SHALL have no admin pages or screens and SHALL NOT link to the LiteLLM admin site. Admins SHALL reach the admin site by opening its own URL. The only extra an admin gets in KeyConnect is the "All groups" metrics scope defined in web-frontend. Admins see traffic, spend and request logs in the LiteLLM admin site.

#### Scenario: Admin signs in to the web client
- **WHEN** a user with the `keyconnect-admin` role opens the web client
- **THEN** the sidebar shows API access, Desktop app and the metrics tabs only
- **AND** no page, menu item or link points to the LiteLLM admin site

#### Scenario: Admin opens the desktop app
- **WHEN** a user with the `keyconnect-admin` role opens the desktop app
- **THEN** the app shows no Admin screen and no link to the LiteLLM admin site

### Requirement: LiteLLM admin site runs unchanged on its own subdomain
The admin interface SHALL be LiteLLM's own admin site, unmodified, served at `gateway.<domain>` on the configurable KeyConnect domain. It SHALL show the KeyConnect logo for light and dark and the KeyConnect favicon, set only through LiteLLM's configuration.

#### Scenario: Admin site address and branding
- **WHEN** the domain is `keyconnect.example.com` and an admin opens `https://gateway.keyconnect.example.com`
- **THEN** LiteLLM's admin site loads with the KeyConnect logo and favicon
- **AND** the KeyConnect web client at `https://keyconnect.example.com` is unaffected

### Requirement: Hosts and the auth gate
The proxy SHALL serve three hosts: `<domain>` (web client, `/api`, `/auth`, `/v1`), `gateway.<domain>` (LiteLLM admin site) and `kcadmin.<domain>` (Keycloak admin console). Every request SHALL pass Caddy `forward_auth` to keyconnect-api `/internal/authz`. Caddy SHALL trust no proxies, so the client IP is Caddy's remote address.

#### Scenario: Keycloak admin console only on its host
- **WHEN** a browser requests `https://keyconnect.example.com/auth/admin/`
- **THEN** the proxy blocks it
- **AND** the Keycloak admin console is reachable only at `https://kcadmin.keyconnect.example.com`

#### Scenario: Spoofed forwarding header
- **WHEN** a client sends `X-Forwarded-For: 10.0.0.1` from address 203.0.113.7
- **THEN** keyconnect-api treats 203.0.113.7 as the client IP

### Requirement: Admin hosts need an admin session
`gateway.<domain>` and `kcadmin.<domain>` SHALL require their own host-scoped OIDC session cookie issued only to a user with the `keyconnect-admin` role, a completed second factor and a recent sign-in (see `web-security`). LiteLLM UI login with a virtual key MUST be disabled.

#### Scenario: Member is refused
- **WHEN** a member without the `keyconnect-admin` role opens `https://gateway.keyconnect.example.com`
- **THEN** the auth gate refuses access and no admin site page is shown

#### Scenario: Admin signs in with SSO
- **WHEN** a user with the `keyconnect-admin` role and a second factor opens `https://gateway.keyconnect.example.com`
- **THEN** they sign in through the same Keycloak login used for KeyConnect

#### Scenario: Virtual key login refused
- **WHEN** someone tries to sign in to the LiteLLM admin site with a virtual key
- **THEN** the sign-in is refused

### Requirement: Management paths blocked on the main host
LiteLLM management paths (`/key/*`, `/model/*`, `/team/*`, `/user/*`, `/reload/*`, `/config/*`, `/global/*`, `/spend/*` and other non-inference paths) SHALL be blocked on `<domain>` and allowed on `gateway.<domain>` only for an admin session. keyconnect-api SHALL reach LiteLLM management only on the internal compose network.

#### Scenario: Management call on the main host
- **WHEN** a client sends `POST https://keyconnect.example.com/key/generate` with any credential
- **THEN** the proxy blocks it and LiteLLM never receives it

#### Scenario: Management call without an admin session
- **WHEN** a client sends `GET https://gateway.keyconnect.example.com/model/info` with only a virtual key
- **THEN** the auth gate refuses it

### Requirement: Master key confined
The LiteLLM master key SHALL be present only in the environment of the litellm and keyconnect-api containers and MUST NOT appear in any log.

#### Scenario: Container environments
- **WHEN** the environment of every container in the stack is inspected
- **THEN** only litellm and keyconnect-api hold the master key

### Requirement: Only admins are LiteLLM users
Only `keyconnect-admin` users SHALL exist as LiteLLM internal users, with role `proxy_admin`, created and removed by the identity sync. Members MUST NOT be LiteLLM users; their API keys are LiteLLM team keys (team = group) carrying `kc_user` metadata (see `identity`).

#### Scenario: Member creates a key
- **WHEN** a member creates an API key
- **THEN** LiteLLM has a team key for the member's group with `kc_user` set to the member and no LiteLLM user for the member

#### Scenario: Admin role removed
- **WHEN** the `keyconnect-admin` role is removed from a user in Keycloak
- **THEN** the next sync removes that user's LiteLLM internal user

### Requirement: At most 5 admins
KeyConnect SHALL stay within LiteLLM's 5 free SSO users. When a 6th user gets the `keyconnect-admin` role, the sync SHALL NOT create a LiteLLM user for them and SHALL show a clear message and log it.

#### Scenario: Sixth admin
- **WHEN** 5 admins exist and a 6th user is given the `keyconnect-admin` role
- **THEN** the 6th user cannot sign in to the admin site and sees "KeyConnect supports at most 5 admins"
- **AND** the refusal is logged

### Requirement: Accounts are LiteLLM deployments with KeyConnect metadata
Each connected account SHALL be exactly one wildcard LiteLLM deployment written by KeyConnect. Its `model_info` SHALL carry `kc_account`, `kc_owner`, `kc_group`, `kc_plan`, `kc_token_expires`, `kc_status`, `kc_windows` and `kc_models`, written at most every 5 minutes for display (enforcement uses KeyConnect's ledger, see `gateway-runtime`).

#### Scenario: Claude Max account connected
- **WHEN** owner Ana in group "platform" connects a Claude Max subscription
- **THEN** LiteLLM has one `anthropic/*` deployment for it
- **AND** its `model_info` shows `kc_owner` Ana, `kc_group` "platform", the plan, the token expiry, the status, the quota windows and the allowed models

#### Scenario: Status change visible to the admin
- **WHEN** the account's login expires and it needs the owner to sign in again
- **THEN** the deployment's `kc_status` and `kc_token_expires` in the admin site reflect it within 5 minutes

### Requirement: Desired state per account
KeyConnect SHALL keep a desired-state record per account with `admin_disabled` and `admin_removed` flags. Reconcile SHALL overwrite only the credentials and `kc_*` fields of active accounts and MUST NOT re-enable or recreate a deployment an admin disabled or deleted.

#### Scenario: Reconcile on a disabled account
- **WHEN** an admin-disabled account's token is refreshed
- **THEN** reconcile leaves the deployment disabled

### Requirement: Admin disables an account
When an admin disables an account deployment in the LiteLLM admin site, KeyConnect SHALL set `admin_disabled`, stop routing to the account and show the owner that the account is paused by an admin.

#### Scenario: Admin disables an account
- **WHEN** an admin disables Ana's account deployment in the admin site
- **THEN** KeyConnect stops routing to it and Ana's desktop app shows the account as paused by an admin
- **AND** the next reconcile does not re-enable it

### Requirement: Admin deletes an account
When an admin deletes an account deployment, KeyConnect SHALL mark the account "removed by admin": polling and refresh stop, gifts on it end, queue entries for it are removed and the owner is notified. The account SHALL return only when the owner explicitly reconnects it.

#### Scenario: Admin deletes an account
- **WHEN** an admin deletes Ana's Claude deployment that carries one active gift
- **THEN** the next reconcile does not recreate it, the gift ends, token refresh stops and Ana is notified

#### Scenario: Owner reconnects
- **WHEN** Ana reconnects the removed account in the desktop app
- **THEN** a new deployment is created and the "removed by admin" mark is cleared

### Requirement: Deleted keys are not resurrected
A KeyConnect API key deleted in LiteLLM SHALL be marked revoked in KeyConnect and its owner notified; reconcile MUST NOT recreate it.

#### Scenario: Admin deletes a member's key
- **WHEN** an admin deletes Ben's key "laptop" in the admin site
- **THEN** KeyConnect lists "laptop" as Revoked, notifies Ben and does not recreate the key

### Requirement: Foreign objects are disabled
Keys, teams or deployments created in LiteLLM outside KeyConnect SHALL be disabled at the next reconcile, logged and reported as an operator alert.

#### Scenario: Key created in the admin site
- **WHEN** an admin creates a virtual key directly in the LiteLLM admin site
- **THEN** the next reconcile blocks that key, writes an audit event and raises an operator alert

### Requirement: Sharing rules stored as one group attribute
Sharing rules SHALL be stored in the Keycloak group attribute `keyconnect.sharing` as JSON `{highestLimit, defaultLimit, biggestGift, leftoverMargin, askExpiryDays, providerHighestLimit}`, where `providerHighestLimit` maps a provider to a percent. Realm defaults SHALL come from KeyConnect configuration in git. KeyConnect SHALL read them at each sync and offer no screen to edit them.

#### Scenario: Group overrides the default
- **WHEN** the configured default highest limit is 80 and group "platform" has `keyconnect.sharing` with `highestLimit` 70
- **THEN** owners in "platform" can set at most 70% and owners in other groups at most 80%

#### Scenario: Default applies without a value
- **WHEN** a group's `keyconnect.sharing` has no `biggestGift` and the configured default is 50
- **THEN** a gift in that group can be at most 50%

#### Scenario: Rule change is picked up
- **WHEN** an admin changes a group's `askExpiryDays` in Keycloak
- **THEN** KeyConnect applies the new value within 5 minutes without a restart

### Requirement: Sharing rules validation
Sharing rule percents SHALL be integers and multiples of 5, with 10 <= highestLimit <= 100, defaultLimit <= highestLimit and 5 <= biggestGift <= highestLimit. A malformed value MUST NOT be applied: KeyConnect keeps the last valid value, logs it and raises an operator alert.

#### Scenario: Malformed attribute
- **WHEN** group "platform" sets `highestLimit` to 73
- **THEN** KeyConnect keeps the last valid highest limit, logs the error and raises an operator alert

#### Scenario: Default above the highest limit
- **WHEN** a group sets `defaultLimit` 80 and `highestLimit` 70
- **THEN** the value is rejected and the last valid rules stay in force

### Requirement: Lowered bounds clamp stored values
When a sharing rule bound is lowered, stored limits and gifts above it SHALL be clamped to the new bound at the next sync and their owners notified.

#### Scenario: Highest limit lowered
- **WHEN** group "platform" lowers `highestLimit` from 80 to 60 and Ana's limit is 75
- **THEN** at the next sync Ana's limit becomes 60 and Ana is notified

### Requirement: People and groups are managed in Keycloak
People, groups and roles SHALL be managed only in Keycloak. KeyConnect SHALL offer no screen to add, remove or move people or groups. Their mirroring into LiteLLM is defined in identity.

#### Scenario: Adding a person
- **WHEN** an admin wants to give a new colleague access
- **THEN** the admin adds the colleague to a group in Keycloak and no KeyConnect screen is involved

### Requirement: Gateway updates are pull requests
Updates to the LiteLLM version SHALL arrive as a Renovate pull request gated by the conformance suites in CI and applied only when a person merges it. KeyConnect SHALL offer no update page. The pipeline and rollback are defined in gateway-runtime.

#### Scenario: New LiteLLM release
- **WHEN** Renovate finds a newer LiteLLM `main-stable` image
- **THEN** a pull request bumping the pinned digest is opened and CI runs the conformance suites on it
- **AND** nothing is released until a person merges it

### Requirement: Settings change through git
Deployment settings (Keycloak connection, model sources, benchmark key, notifications, sharing rule defaults) SHALL be deployment configuration and secrets changed through git, not through any KeyConnect or admin screen.

#### Scenario: Changing a model source
- **WHEN** an admin wants to change a model source setting
- **THEN** the change is a commit to the deployment configuration and its history is in git

### Requirement: One owner per thing
Keycloak SHALL own people, groups and sharing rules. KeyConnect SHALL own virtual keys, key limits, teams, account deployments and the model map in LiteLLM. The LiteLLM admin site SHALL own aliases, fallbacks, guardrails, MCP servers and cache, and KeyConnect SHALL never change those.

#### Scenario: Admin-made alias is left alone
- **WHEN** an admin creates a model alias and a fallback in the admin site
- **THEN** every later reconcile leaves the alias and fallback unchanged

### Requirement: Reconcile every 5 minutes and after each change
KeyConnect SHALL reconcile the LiteLLM data it owns every 5 minutes and right after each of its own changes. A conflicting edit made in LiteLLM to a KeyConnect-owned field (key limits, credentials, `kc_*` fields) SHALL be put back to KeyConnect's value and recorded as an audit event.

#### Scenario: Edited key limit is put back
- **WHEN** an admin raises the RPM limit of a KeyConnect-managed virtual key from 120 to 500 in the admin site
- **THEN** within 5 minutes the limit is back to 120
- **AND** an audit event records the key, the edited value and the restored value

#### Scenario: Edited account metadata is put back
- **WHEN** someone changes `kc_owner` on an account deployment in the admin site
- **THEN** the next reconcile restores the original `kc_owner` and records an audit event

#### Scenario: Reconcile after a KeyConnect change
- **WHEN** a user creates a new API key
- **THEN** a reconcile runs right after, without waiting for the 5-minute cycle

### Requirement: Admin audit sources
The admin audit trail SHALL consist of Keycloak admin events, the git history of deployment configuration, and KeyConnect's append-only `audit_events` table (see `web-security`). Reconcile events SHALL name the actor from the `gateway.<domain>` auth gate access log when matched, else "unknown admin (LiteLLM admin site)".

#### Scenario: Tracing a sharing rule change
- **WHEN** an auditor asks who changed group "platform"'s highest limit
- **THEN** the Keycloak admin events show the admin, the time and the old and new value

#### Scenario: Unmatched LiteLLM edit
- **WHEN** reconcile restores a key limit and no admin request in the auth gate access log matches the edit
- **THEN** the audit event's actor is "unknown admin (LiteLLM admin site)"
