# litellm-admin Specification

## Purpose
Defines administration of KeyConnect: LiteLLM's own admin site is the only admin interface, on its own subdomain, for admins only, unlinked from KeyConnect; the hosts, route classes and the auth gate in front of the admin hosts; admin sign-in and break-glass access; where each admin job lives; and how KeyConnect reconciles the data it owns in LiteLLM.

## Requirements

### Requirement: KeyConnect has no admin pages and no admin links
The web client and the desktop app SHALL have no admin pages or screens and SHALL NOT link to the LiteLLM admin site. Admins SHALL reach the admin site by opening its own URL. The only extra an admin gets in KeyConnect is the "All groups" metrics scope defined in web-frontend. Admins see traffic, spend and request logs in the LiteLLM admin site.

#### Scenario: Admin signs in to the web client
- **WHEN** a user with the `keyconnect-admin` role opens the web client
- **THEN** the sidebar shows API access, Desktop app and the metrics tabs only
- **AND** no page, menu item or link points to the LiteLLM admin site

#### Scenario: Admin opens the desktop app
- **WHEN** a user with the `keyconnect-admin` role opens the desktop app
- **THEN** the app shows no Admin screen and no link to the LiteLLM admin site

### Requirement: Admins are read-only in KeyConnect
Admins SHALL be read-only in KeyConnect. In the LiteLLM admin site the `proxy_admin` role MAY write, and drift in KeyConnect-owned data SHALL be reconciled. An admin with no group SHALL get empty `me` and `group` metrics scopes with "You have no group", while the `all` scope works.

#### Scenario: Admin without a group
- **WHEN** an admin with no group opens the metrics tabs
- **THEN** the `me` and `group` scopes show "You have no group" and the All groups scope shows data

### Requirement: LiteLLM admin site runs unchanged on its own subdomain
The admin interface SHALL be LiteLLM's own admin site, unmodified. It is served on the LiteLLM admin hostname, a setting with default `gateway.<domain>` on the configurable KeyConnect domain. It SHALL show the KeyConnect logo for LiteLLM's light and dark theme and the KeyConnect favicon, set only through LiteLLM's configuration. The theme follows LiteLLM's own theme toggle (default light), not `prefers-color-scheme`, because an unchanged LiteLLM reads only its toggle.

#### Scenario: Admin site address and branding
- **WHEN** the domain is `keyconnect.example.com` and an admin opens `https://gateway.keyconnect.example.com`
- **THEN** LiteLLM's admin site loads with the KeyConnect logo and favicon
- **AND** the KeyConnect web client at `https://keyconnect.example.com` is unaffected

#### Scenario: Custom admin hostname
- **WHEN** the LiteLLM admin hostname setting is `llm-admin.corp.example`
- **THEN** LiteLLM's admin site is served at `https://llm-admin.corp.example` behind the auth gate

#### Scenario: Dark theme logo
- **WHEN** an admin switches LiteLLM's theme toggle to dark
- **THEN** the visible logo is the KeyConnect dark logo

### Requirement: Three hosts
The edge SHALL serve three hosts:
- `<domain>`: web client, `/api`, `/auth`, `/v1`;
- the LiteLLM admin host (default `gateway.<domain>`): the LiteLLM admin site;
- the Keycloak admin host (default `kcadmin.<domain>`): the Keycloak admin console.

The edge's path matchers SHALL be segment-exact (for example `/api/*`), whatever proxy implements the edge.

#### Scenario: Keycloak admin console only on its host
- **WHEN** a browser requests `https://keyconnect.example.com/auth/admin/`
- **THEN** the edge blocks it
- **AND** the Keycloak admin console is reachable only at `https://kcadmin.keyconnect.example.com`

#### Scenario: Segment-exact matcher
- **WHEN** a client requests `https://keyconnect.example.com/apix/status`
- **THEN** the request is not handled by the `/api/*` route

### Requirement: Keycloak admin console for admins
The `keyconnect-admin` role SHALL be a composite role that includes the `realm-management` roles of the `keyconnect` realm (such as manage-users, view-users and manage-groups). Admins SHALL sign in to the Keycloak admin console at `kcadmin.<domain>` behind the auth gate. The realm export SHALL hold this role definition.

#### Scenario: Admin manages a group
- **WHEN** a `keyconnect-admin` user with a gate session opens `https://kcadmin.keyconnect.example.com`
- **THEN** the admin can add a user to group "platform" in the `keyconnect` realm

#### Scenario: Role in the realm export
- **WHEN** the realm export is imported into a new Keycloak
- **THEN** `keyconnect-admin` exists as a composite role including `manage-users`, `view-users` and `manage-groups`

### Requirement: Auth gate only on the admin hosts
The edge's auth check against keyconnect-api `/internal/authz` SHALL apply only to the LiteLLM admin host and the Keycloak admin host. On `<domain>`, `/v1` MUST NOT pass through keyconnect-api except `GET /v1/models` and `GET /v1/models/{id}`; model requests are authenticated by LiteLLM virtual keys. Route classes for `<domain>` are defined by `web-security`.

#### Scenario: Inference while keyconnect-api is down
- **WHEN** keyconnect-api is stopped and a client sends `POST /v1/responses` with a valid API key to `<domain>`
- **THEN** the request reaches LiteLLM without a call to `/internal/authz`

### Requirement: Internal paths not exposed
Paths under `/internal/*` SHALL be reachable only on the deployment's internal network. The edge MUST answer HTTP 404 for `/internal/*` on every public host.

#### Scenario: External call to the authz endpoint
- **WHEN** a client sends `GET https://keyconnect.example.com/internal/authz` with crafted forwarding headers
- **THEN** the edge answers HTTP 404 and keyconnect-api never receives it

### Requirement: Trusted proxies are an operator setting
Trusted proxies SHALL be one operator setting with default none, used by both the edge and keyconnect-api. With the default, the client IP MUST be the edge's TCP peer address.

#### Scenario: Spoofed forwarding header
- **WHEN** trusted proxies is unset and a client sends `X-Forwarded-For: 10.0.0.1` from address 203.0.113.7
- **THEN** keyconnect-api treats 203.0.113.7 as the client IP

### Requirement: Admin hosts need an admin session
The auth gate SHALL authenticate admins on `gateway.<domain>` and `kcadmin.<domain>` through the OIDC client `kc-gate` and issue a host-scoped session only to a user with the `keyconnect-admin` role, an `acr` value proving a second factor, and a sign-in within `max_age` 12 hours (see `web-security`). An admin without MFA SHALL get Keycloak's required action to enrol it.

#### Scenario: Member is refused
- **WHEN** a member without the `keyconnect-admin` role opens `https://gateway.keyconnect.example.com`
- **THEN** the auth gate refuses access and no admin site page is shown

#### Scenario: Sign-in older than 12 hours
- **WHEN** an admin's last Keycloak sign-in was 13 hours ago and they open `https://gateway.keyconnect.example.com`
- **THEN** the gate sends them to Keycloak to sign in again

#### Scenario: Admin without a second factor
- **WHEN** a `keyconnect-admin` user with no second factor configured signs in at the gate
- **THEN** Keycloak asks them to enrol a second factor before the gate issues a session

### Requirement: Gate session lifetime and re-check
The auth gate session SHALL last at most 8 hours, and `/internal/authz` SHALL re-check the `keyconnect-admin` role and the session against the membership store on every request.

#### Scenario: Gate session expires
- **WHEN** an admin's gate session was issued 8 hours and 1 minute ago
- **THEN** the next request to `gateway.<domain>` is sent to sign in again

#### Scenario: Role removed during a session
- **WHEN** an admin's `keyconnect-admin` role is removed while their gate session is 1 hour old
- **THEN** the next request to `gateway.<domain>` is refused by `/internal/authz`

### Requirement: LiteLLM admin site signs in with its own SSO
After the gate, LiteLLM's admin site SHALL sign the admin in with its own SSO against the same Keycloak through the OIDC client `litellm-admin`, silently because the Keycloak session exists. LiteLLM UI login with a password, the master key or a virtual key MUST be blocked at the gate.

#### Scenario: Admin signs in with SSO
- **WHEN** a user with the `keyconnect-admin` role and a gate session opens `https://gateway.keyconnect.example.com`
- **THEN** LiteLLM's SSO completes against Keycloak without asking for credentials again

#### Scenario: Master key login refused
- **WHEN** someone with a gate session submits the master key to the LiteLLM UI login form
- **THEN** the gate blocks the login request and LiteLLM never receives it

#### Scenario: Virtual key login refused
- **WHEN** someone tries to sign in to the LiteLLM admin site with a virtual key
- **THEN** the sign-in is refused

### Requirement: Break-glass and bootstrap access
The first Keycloak admin SHALL be created with `kc.sh bootstrap-admin`. For break-glass, the LiteLLM UI SHALL NOT be published. It is reached with the master key from inside the deployment's internal network, for example by `docker compose exec` or an SSH tunnel. Only the edge's entry points, as the setup publishes them, SHALL be reachable from outside. Both procedures SHALL be documented in `docs/deploy.md`.

#### Scenario: Keycloak unavailable
- **WHEN** Keycloak is down and an operator opens an SSH tunnel to the LiteLLM container on the internal network
- **THEN** the operator can sign in to the LiteLLM UI with the master key through the tunnel

#### Scenario: Published ports
- **WHEN** the published ports of the running stack are listed
- **THEN** only the edge's ports are published and no LiteLLM port is

### Requirement: Management paths blocked on the main host
On `<domain>` only the `/v1` allowlist defined by `gateway-runtime` SHALL reach LiteLLM. Every LiteLLM management path (such as `/key/*`, `/model/*`, `/team/*`, `/user/*`, `/reload/*`, `/config/*`, `/global/*` and `/spend/*`) MUST be blocked there. It is allowed on the LiteLLM admin host only for an admin session. keyconnect-api SHALL reach LiteLLM management only on the deployment's internal network.

#### Scenario: Management call on the main host
- **WHEN** a client sends `POST https://keyconnect.example.com/key/generate` with any credential
- **THEN** the edge blocks it and LiteLLM never receives it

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
KeyConnect SHALL stay within LiteLLM's 5 free SSO users. The gate SHALL refuse `gateway.<domain>` to admins beyond the first 5, ordered by admin grant time, with "LiteLLM admin seats are full", so LiteLLM never auto-creates a 6th user; the sync SHALL NOT create one and SHALL log it. The 6th admin SHALL keep the KeyConnect admin role, including the All groups metrics scope. When a seat frees, the gate SHALL admit the next admin only after the sync confirms the old LiteLLM user is deleted.

#### Scenario: Sixth admin
- **WHEN** 5 admins exist and a 6th user is given the `keyconnect-admin` role
- **THEN** the gate refuses the 6th user at `gateway.<domain>` with "LiteLLM admin seats are full" and LiteLLM creates no user for them
- **AND** the refusal is logged
- **AND** the 6th user still sees the All groups metrics scope in the web client

#### Scenario: Seat freed
- **WHEN** one of the first 5 admins loses the `keyconnect-admin` role while a 6th admin waits
- **THEN** the gate keeps refusing the 6th admin until the sync confirms the old LiteLLM user is deleted, then admits them, and LiteLLM never holds 6 users

### Requirement: Accounts are LiteLLM deployments with KeyConnect metadata
Each connected account SHALL be exactly one wildcard LiteLLM deployment written by KeyConnect. Its `model_info` SHALL carry `kc_account`, `kc_owner`, `kc_group`, `kc_plan`, `kc_token_expires`, `kc_status`, `kc_models` and, on KeyConnect's own pauses, `kc_paused_by: keyconnect`, written only when account state changes and used for display (enforcement uses KeyConnect's ledger, see `gateway-runtime`). Admins see quota in the metrics tabs (All groups), not in model_info.

#### Scenario: Claude Max account connected
- **WHEN** owner Ana in group "platform" connects a Claude Max subscription
- **THEN** LiteLLM has one `anthropic/*` deployment for it
- **AND** its `model_info` shows `kc_owner` Ana, `kc_group` "platform", the plan, the token expiry, the status and the allowed models

#### Scenario: Status change visible to the admin
- **WHEN** the account's login expires and it needs the owner to sign in again
- **THEN** KeyConnect writes the new `kc_status` and `kc_token_expires` to the deployment when the state changes

#### Scenario: Routine refresh shows the new expiry
- **WHEN** an account's token is refreshed and its status stays active
- **THEN** one `/model/update` call writes the new `api_key` and `kc_token_expires`, and the admin site shows the new expiry

### Requirement: Desired state per account
KeyConnect SHALL keep a desired-state record per account with `admin_disabled` and `admin_removed` flags. Reconcile SHALL overwrite only the credentials and `kc_*` fields of active accounts and MUST NOT re-enable or recreate a deployment an admin disabled or deleted.

#### Scenario: Reconcile on a disabled account
- **WHEN** an admin-disabled account's token is refreshed
- **THEN** reconcile leaves the deployment disabled

### Requirement: Admin disables an account
An admin SHALL disable an account by setting `kc_status: paused` in the deployment's `model_info` in the LiteLLM admin site, unless a spike finds a native disable flag. Only such an edit absent from KeyConnect's write log SHALL count as an admin disable; KeyConnect's own pauses carry `kc_paused_by: keyconnect`. KeyConnect SHALL then set `admin_disabled`, stop routing and show the owner "Paused by an admin". Reconcile MUST NOT restore `kc_status` on such an account.

#### Scenario: Admin disables an account
- **WHEN** an admin sets `kc_status: paused` in the `model_info` of Ana's account deployment in the admin site
- **THEN** KeyConnect stops routing to it and Ana's desktop app shows the account as paused by an admin
- **AND** the next reconcile does not re-enable it

#### Scenario: KeyConnect's own pause
- **WHEN** KeyConnect pauses Ana's account because Ana left every group and writes `kc_status: paused` with `kc_paused_by: keyconnect`
- **THEN** the account is not marked `admin_disabled` and resumes when Ana is back in exactly one group

#### Scenario: Admin re-enables an account
- **WHEN** an admin changes `kc_status` from `paused` back to `active` on Ana's admin-disabled deployment
- **THEN** the next reconcile clears `admin_disabled`, routing resumes and Ana's desktop app shows the account as active

### Requirement: Admin delete detection
KeyConnect SHALL detect an admin delete by comparing its desired-state record and its own write log with LiteLLM: a deployment missing after a successful KeyConnect write is an admin delete. When more than 20% of KeyConnect deployments vanish at once (a restore or crash), reconcile SHALL recreate them and raise an operator alert instead of marking them removed.

#### Scenario: One deployment missing
- **WHEN** 1 of 10 KeyConnect deployments is missing after KeyConnect's last successful write to it
- **THEN** that account is treated as deleted by an admin

#### Scenario: Mass disappearance
- **WHEN** 3 of 10 KeyConnect deployments vanish between two reconciles
- **THEN** reconcile recreates all 3 and raises an operator alert, and no account is marked "removed by admin"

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
- **THEN** KeyConnect marks "laptop" revoked (no longer listed), notifies Ben and does not recreate the key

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
Sharing rule percents SHALL be integers and multiples of 5, with 10 <= highestLimit <= 100, defaultLimit <= highestLimit and 5 <= biggestGift <= highestLimit. `askExpiryDays` SHALL be an integer 1..30 and `leftoverMargin` a percent 0..50 in steps of 5. A malformed value MUST NOT be applied: KeyConnect keeps the last valid value, or the realm defaults when none exists, logs it and raises an operator alert.

#### Scenario: Malformed attribute
- **WHEN** group "platform" sets `highestLimit` to 73
- **THEN** KeyConnect keeps the last valid highest limit, logs the error and raises an operator alert

#### Scenario: Default above the highest limit
- **WHEN** a group sets `defaultLimit` 80 and `highestLimit` 70
- **THEN** the value is rejected and the last valid rules stay in force

#### Scenario: Ask expiry out of range
- **WHEN** a group sets `askExpiryDays` to 31 while its last valid value is 7
- **THEN** KeyConnect keeps 7, logs the error and raises an operator alert, while 30 would be accepted

#### Scenario: Leftover margin not a step
- **WHEN** a group sets `leftoverMargin` to 12
- **THEN** the value is rejected and the last valid margin stays in force

#### Scenario: Malformed first value
- **WHEN** a new group's first `keyconnect.sharing` value has `highestLimit` 73
- **THEN** the group uses the realm defaults, and KeyConnect logs the error and raises an operator alert

### Requirement: Lowered bounds clamp stored values
When a sharing rule bound is lowered, at the next sync the stored limit SHALL be clamped first; if the account's gifts then exceed the new limit, the newest gifts SHALL shrink first, in steps of 5. A gift that would drop below 5% ends, and its owner and receiver are notified that the gift ended. Owners and receivers SHALL be notified and the clamp audited. System clamps are exempt from the rule that a limit cannot drop below its gifts.

#### Scenario: Highest limit lowered
- **WHEN** group "platform" lowers `highestLimit` from 80 to 60 and Ana's limit is 75
- **THEN** at the next sync Ana's limit becomes 60 and Ana is notified

#### Scenario: Gifts exceed the clamped limit
- **WHEN** Ana's limit is clamped from 75 to 50 and her account carries an older gift of 30% to Ben and a newer gift of 30% to Cara
- **THEN** Cara's gift shrinks to 20%, Ben's stays 30%, Ana, Ben and Cara are notified and an audit event records the clamp

#### Scenario: Clamp ends a gift
- **WHEN** Ana's limit is clamped from 75 to 40 and her account carries gifts of 30% to Ben, 20% to Cara and 15% to Dan, oldest first
- **THEN** Dan's gift ends, Cara's shrinks to 10%, Ben's stays 30%, Ana and Cara are notified of the shrink, Ana and Dan that Dan's gift ended, and the clamp is audited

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
Keycloak SHALL own people, groups and sharing rules. KeyConnect SHALL own virtual keys, key limits, teams, account deployments and the model map in LiteLLM. The LiteLLM admin site SHALL own aliases, fallbacks, guardrails, MCP servers and cache, and KeyConnect SHALL change those only as the KeyConnect model group guard requires.

#### Scenario: Admin-made alias is left alone
- **WHEN** an admin creates a model alias and a fallback that stay within one provider family in the admin site
- **THEN** every later reconcile leaves the alias and fallback unchanged

### Requirement: KeyConnect model group guard
On KeyConnect model groups the reconcile SHALL disable content-modifying guardrails (default on, not logging-only, presidio or any mask action) and remove any alias or fallback target that crosses provider family, each logged at error, audited and alerted. Family is the model id's provider prefix (`chatgpt` is OpenAI, `gemini` Google); a bare name has none and is only logged. The plugin SHALL send every KeyConnect request with the response cache off (`no-cache`, `no-store`).

#### Scenario: Cross-family fallback
- **WHEN** an admin adds a fallback from `anthropic/claude-sonnet-4-5` to `openai/gpt-4.1` in the admin site
- **THEN** the next reconcile removes that fallback target, logs it, writes an audit event and raises an operator alert

#### Scenario: Cross-family alias and masking guardrail
- **WHEN** an admin adds the alias `anthropic/best` to `openai/gpt-4.1`, a default-on PII mask guardrail and a logging-only guardrail
- **THEN** the next reconcile removes the alias and turns the mask guardrail's `default_on` off, each logged, audited and alerted, and leaves the logging-only guardrail untouched

#### Scenario: Guardrail change refused by LiteLLM
- **WHEN** LiteLLM refuses to update a content-modifying guardrail
- **THEN** the reconcile logs an error and raises an alert, writes no audit event and keeps the rest of its pass

#### Scenario: Response cache enabled
- **WHEN** an admin turns on the response cache in LiteLLM
- **THEN** two identical KeyConnect requests both reach the provider and nothing is stored in the cache

### Requirement: Reconcile every 5 minutes and after each change
KeyConnect SHALL reconcile the LiteLLM data it owns every 5 minutes and right after each of its own changes. A conflicting edit made in LiteLLM to a KeyConnect-owned field (key limits, credentials, `kc_*` fields) SHALL be put back to KeyConnect's value and recorded as an audit event, except an admin disable through `kc_status: paused` made outside KeyConnect's write log. A key KeyConnect blocked through `/key/block` is KeyConnect-owned state, not a conflicting edit.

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
The admin audit trail SHALL consist of Keycloak admin events, the git history of deployment configuration, and KeyConnect's append-only `audit_events` table recording every key action, gift change, reconcile correction and Keycloak admin event (see `web-security`). Reconcile events SHALL name the actor, best effort, from a `gateway.<domain>` auth gate access log entry within 2 minutes of the edit, else "unknown admin (LiteLLM admin site)".

#### Scenario: Tracing a sharing rule change
- **WHEN** an auditor asks who changed group "platform"'s highest limit
- **THEN** the Keycloak admin events show the admin, the time and the old and new value

#### Scenario: Unmatched LiteLLM edit
- **WHEN** reconcile restores a key limit and no admin request in the auth gate access log falls within 2 minutes of the edit
- **THEN** the audit event's actor is "unknown admin (LiteLLM admin site)"
