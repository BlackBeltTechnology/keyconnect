# litellm-admin Specification

## Purpose
Defines administration of KeyConnect: LiteLLM's own admin site is the only admin interface, on its own subdomain, for admins only, unlinked from KeyConnect, plus where each admin job lives and how KeyConnect reconciles the data it owns in LiteLLM.

## ADDED Requirements

### Requirement: KeyConnect has no admin pages and no admin links
The web client and the desktop app SHALL have no admin pages or screens and SHALL NOT link to the LiteLLM admin site. Admins SHALL reach the admin site by opening its own URL. The only extra an admin gets in KeyConnect is the "All groups" metrics scope defined in web-frontend.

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

### Requirement: Admin site access is admin-only Keycloak SSO
The LiteLLM admin site SHALL use Keycloak SSO in the same realm as KeyConnect and SHALL admit only users with the `keyconnect-admin` role. The proxy in front of it SHALL also enforce that role. Admin-role users SHALL stay within LiteLLM's 5 free SSO users.

#### Scenario: Member is refused
- **WHEN** a member without the `keyconnect-admin` role opens `https://gateway.keyconnect.example.com`
- **THEN** the proxy refuses access and no admin site page is shown

#### Scenario: Admin signs in with SSO
- **WHEN** a user with the `keyconnect-admin` role opens `https://gateway.keyconnect.example.com`
- **THEN** they sign in through the same Keycloak login used for KeyConnect

### Requirement: Accounts are LiteLLM deployments with KeyConnect metadata
Each connected account SHALL be exactly one wildcard LiteLLM deployment written by KeyConnect. Its `model_info` SHALL carry `kc_account`, `kc_owner`, `kc_group`, `kc_plan`, `kc_token_expires`, `kc_status` and `kc_windows`, kept current as the account changes, so admins see them in the deployment's detail and raw JSON.

#### Scenario: Claude Max account connected
- **WHEN** owner Ana in group "platform" connects a Claude Max subscription
- **THEN** LiteLLM has one `anthropic/*` deployment for it
- **AND** its `model_info` shows `kc_owner` Ana, `kc_group` "platform", the plan, the token expiry, the status and the quota windows

#### Scenario: Status change visible to the admin
- **WHEN** the account's login expires and it needs the owner to sign in again
- **THEN** the deployment's `kc_status` and `kc_token_expires` in the admin site reflect it after the next reconcile

### Requirement: Account health and lifecycle actions are LiteLLM's
Health, test connection, disable and delete of an account deployment SHALL be done in the LiteLLM admin site. KeyConnect SHALL respect a disable or delete made there and SHALL NOT recreate or re-enable the deployment. Sign-in reminders and quota cooldowns SHALL run automatically and need no admin action.

#### Scenario: Admin disables an account
- **WHEN** an admin disables Ana's account deployment in the admin site
- **THEN** KeyConnect stops routing to it and the next reconcile does not re-enable it
- **AND** the change is recorded in the reconcile log

#### Scenario: Admin deletes an account
- **WHEN** an admin deletes an account deployment in the admin site
- **THEN** the next reconcile does not recreate it

### Requirement: Sharing rules are Keycloak group attributes with realm defaults
Sharing rules (highest limit, default limit for new accounts, biggest gift, leftovers safety margin, ask expiry, lower limits per provider) SHALL be stored as Keycloak group attributes, with realm-level defaults used when a group has no value. KeyConnect SHALL read them at each sync and SHALL offer no screen to edit them.

#### Scenario: Group overrides the realm default
- **WHEN** the realm default highest limit is 80% and group "platform" has a highest limit attribute of 70%
- **THEN** owners in "platform" can set at most 70% and owners in other groups at most 80%

#### Scenario: Default applies without an attribute
- **WHEN** a group has no biggest gift attribute and the realm default is 50%
- **THEN** a gift in that group can be at most 50%

#### Scenario: Rule change is picked up
- **WHEN** an admin changes a group's ask expiry attribute in Keycloak
- **THEN** KeyConnect applies the new value within 5 minutes without a restart

### Requirement: People and groups are managed in Keycloak
People, groups and roles SHALL be managed only in Keycloak. KeyConnect SHALL offer no screen to add, remove or move people or groups. Their mirroring into LiteLLM is defined in identity.

#### Scenario: Adding a person
- **WHEN** an admin wants to give a new colleague access
- **THEN** the admin adds the colleague to a group in Keycloak and no KeyConnect screen is involved

### Requirement: Gateway updates are pull requests
Updates to the LiteLLM version SHALL arrive as a pull request opened by the daily Renovate scan, gated by the conformance suite in CI, and applied only when a person merges it. Rollback SHALL be a revert. KeyConnect SHALL offer no update page. The pipeline itself is defined in gateway-runtime.

#### Scenario: New LiteLLM release
- **WHEN** the daily Renovate scan finds a newer LiteLLM release
- **THEN** a pull request bumping the pinned version is opened and CI runs the conformance suite on it
- **AND** nothing is deployed until a person merges it

#### Scenario: Rollback
- **WHEN** a merged update must be undone
- **THEN** reverting the pull request restores the previous pinned version

### Requirement: Settings change through git
Deployment settings (Keycloak connection, model sources, benchmark key, notifications) SHALL be deployment configuration and secrets changed through git, not through any KeyConnect or admin screen.

#### Scenario: Changing a model source
- **WHEN** an admin wants to change a model source setting
- **THEN** the change is a commit to the deployment configuration and its history is in git

### Requirement: One owner per thing
Keycloak SHALL own people, groups and sharing rules. KeyConnect SHALL own virtual keys, key limits, account deployments and the model map in LiteLLM. The LiteLLM admin site SHALL own aliases, fallbacks, guardrails, MCP servers and cache, and KeyConnect SHALL never change those.

#### Scenario: Admin-made alias is left alone
- **WHEN** an admin creates a model alias and a fallback in the admin site
- **THEN** every later reconcile leaves the alias and fallback unchanged

### Requirement: Reconcile every 5 minutes and after each change
KeyConnect SHALL reconcile the LiteLLM data it owns every 5 minutes and right after each of its own changes. A conflicting edit made in LiteLLM to KeyConnect-owned data SHALL be put back to KeyConnect's value and logged with who, what, before and after, kept 1 year.

#### Scenario: Edited key limit is put back
- **WHEN** an admin raises the RPM limit of a KeyConnect-managed virtual key in the admin site
- **THEN** within 5 minutes the limit is back to KeyConnect's value
- **AND** the log records the key, the edited value and the restored value

#### Scenario: Edited account metadata is put back
- **WHEN** someone changes `kc_owner` on an account deployment in the admin site
- **THEN** the next reconcile restores the original `kc_owner` and logs the change

#### Scenario: Reconcile after a KeyConnect change
- **WHEN** a user creates a new API key
- **THEN** a reconcile runs right after, without waiting for the 5-minute cycle

### Requirement: Admin audit sources
The admin audit trail SHALL consist of Keycloak admin events, the git history of deployment configuration, and KeyConnect's structured log recording who, what, before and after for each change, kept for 1 year.

#### Scenario: Tracing a sharing rule change
- **WHEN** an auditor asks who changed group "platform"'s highest limit
- **THEN** the Keycloak admin events show the admin, the time and the old and new value
