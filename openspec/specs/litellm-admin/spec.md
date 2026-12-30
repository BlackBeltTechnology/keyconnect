# litellm-admin Specification

## Purpose
Defines administration of KeyConnect: LiteLLM's own admin site is the only admin interface, on its own subdomain, for admins only, unlinked from KeyConnect; the hosts, route classes and the auth gate in front of the admin hosts; admin sign-in and break-glass access; where each admin job lives; and how KeyConnect reconciles the data it owns in LiteLLM.

## Requirements

### Requirement: Admin pages live in the LiteLLM plugin
Realm admin pages SHALL exist only as the KeyConnect plugin inside the LiteLLM admin site (admin-plugin). The desktop app SHALL have no admin screens. The web client SHALL have no realm admin pages; it SHALL show admins the "LiteLLM admin" link (web-frontend) and group admins the "My group" section (group-administration). Admins see traffic, spend and request logs in the LiteLLM admin site.

#### Scenario: Admin signs in to the web client
- **WHEN** a user with the `keyconnect-admin` role and no group-admin role opens the web client
- **THEN** the sidebar shows API access, Desktop app, the metrics tabs and the "Admin" section with "LiteLLM admin" only
- **AND** no realm admin page is served by the web client

#### Scenario: Admin opens the desktop app
- **WHEN** a user with the `keyconnect-admin` role opens the desktop app
- **THEN** the app shows no Admin screen and no link to the LiteLLM admin site

#### Scenario: Admin pages in LiteLLM
- **WHEN** a seated admin opens the LiteLLM admin site and chooses "KeyConnect"
- **THEN** the KeyConnect plugin pages are shown

### Requirement: Admins are read-only in KeyConnect
Admins SHALL be read-only in the KeyConnect web client and desktop app. They SHALL write KeyConnect state only through the KeyConnect plugin (admin-plugin). In the LiteLLM admin site the `proxy_admin` role MAY write, and drift in KeyConnect-owned data SHALL be reconciled. An admin with no group SHALL get empty `me` and `group` metrics scopes with "You have no group", while the `all` scope works.

#### Scenario: Admin without a group
- **WHEN** an admin with no group opens the metrics tabs
- **THEN** the `me` and `group` scopes show "You have no group" and the All groups scope shows data

#### Scenario: Admin write outside the plugin
- **WHEN** an admin's web client session calls a sharing-rule write route that is not a group-admin route of their own group
- **THEN** the response is 403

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
KeyConnect SHALL detect a deployment deleted outside KeyConnect by comparing its desired-state record and its own write log with LiteLLM: a deployment missing after a successful KeyConnect write is treated as an admin disable, never as a disconnect. Reconcile SHALL recreate the deployment, mark the account paused by an admin (as "Admin disable detection" does, audited `account.admin_delete_paused`) and keep its stored login alive; only the owner, a group admin or a realm admin disconnects it in KeyConnect. When at least 2 and more than 20% of KeyConnect deployments vanish at once (a restore or crash), reconcile SHALL recreate them unchanged and raise an operator alert instead of pausing them.

#### Scenario: One deployment missing
- **WHEN** 1 of 10 KeyConnect deployments is missing after KeyConnect's last successful write to it
- **THEN** reconcile recreates it, the account shows "Paused by an admin", and its stored tokens are kept and refreshed

#### Scenario: The only deployment is missing
- **WHEN** an install has 1 KeyConnect deployment and an admin deletes it in LiteLLM
- **THEN** reconcile recreates it, the account shows "Paused by an admin", and no mass-disappearance alert is raised

#### Scenario: Mass disappearance
- **WHEN** 3 of 10 KeyConnect deployments vanish between two reconciles
- **THEN** reconcile recreates all 3 and raises an operator alert, and no account is paused or marked "removed by admin"

### Requirement: Admin deletes an account
When an admin deletes an account deployment in the LiteLLM admin site, KeyConnect SHALL NOT disconnect the account: reconcile recreates the deployment paused by an admin ("Admin delete detection"), routing stops, gifts on it pause and the owner is notified that it is paused by an admin. The stored login SHALL stay alive. It returns when an admin re-enables it ("Admin disables an account"); the owner may disconnect it. An account marked "removed by admin" by an older release SHALL return only when the owner explicitly reconnects it.

#### Scenario: Admin deletes an account
- **WHEN** an admin deletes Ana's Claude deployment that carries one active gift
- **THEN** the next reconcile recreates it paused by an admin, the gift pauses, token refresh continues and Ana is notified

#### Scenario: Owner reconnects
- **WHEN** Ana reconnects an account an older release marked "removed by admin"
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
Sharing rule percents SHALL be integers and multiples of 5, with 10 <= highestLimit <= 100, defaultLimit <= highestLimit and 5 <= biggestGift <= highestLimit. `askExpiryDays` SHALL be an integer 1..30 and `leftoverMargin` a percent 0..50 in steps of 5. `sortKeys` SHALL be a non-empty subset of `reset`, `headroom`, `planType`, `provider`, `capacity`, `owner`; `spareOrder` SHALL be 1 to 6 distinct entries, each a key in `sortKeys` with a direction or, for `planType`, `provider` and `owner`, a rank list. A write with a malformed value MUST be refused with the field and the allowed range, and the stored rules stay unchanged. Rules found malformed at upgrade (membership) SHALL be replaced by the group's last valid rules from the 0.4 mirror, or the realm defaults when none exist, logged, and raise an operator alert.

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
The admin audit trail SHALL consist of the git history of deployment configuration and KeyConnect's append-only `audit_events` table recording every key action, gift change, membership, role, group and rule change, and reconcile correction (see `web-security`). Reconcile events SHALL name the actor, best effort, from a `gateway.<domain>` auth gate access log entry within 2 minutes of the edit, else "unknown admin (LiteLLM admin site)".

#### Scenario: Tracing a sharing rule change
- **WHEN** an auditor asks who changed group "platform"'s highest limit
- **THEN** `audit_events` shows the admin, the time, the source and the old and new value

#### Scenario: Unmatched LiteLLM edit
- **WHEN** reconcile restores a key limit and no admin request in the auth gate access log falls within 2 minutes of the edit
- **THEN** the audit event's actor is "unknown admin (LiteLLM admin site)"

### Requirement: Route settings written into account deployments
keyconnect-api SHALL write a route's connection settings into every deployment of its accounts (`litellm_params`
`timeout`, `stream_timeout`, `extra_headers` = the definition's headers plus the admin's) at create, recreate and save.
Reconcile SHALL compare the `litellm_params` KeyConnect writes with the desired state and put drift back with one
`/model/update`, audited `deployment.restore_params` (source `reconcile`, no header values).

#### Scenario: Hand edit on LiteLLM's model page reverted
- **WHEN** an admin changes a DeepSeek account deployment's `timeout` to 5 on LiteLLM's Models page while the DeepSeek
  route has a whole-answer timeout of 300 s
- **THEN** the next reconcile sets it back to 300 and writes a `deployment.restore_params` audit row

#### Scenario: Hand-added header removed
- **WHEN** an admin adds `extra_headers.X-Debug` to an OpenAI API deployment on LiteLLM's page
- **THEN** the next reconcile writes the route's `extra_headers` whole and `X-Debug` is gone

#### Scenario: Saved route settings reach every account
- **WHEN** a realm admin saves header `X-Egress-Token` on the DeepSeek route served by two accounts
- **THEN** both deployments carry it in `extra_headers` and an account connected later is created with it

### Requirement: LiteLLM's built-in agents and chat are switched off
KeyConnect SHALL NOT use LiteLLM's Chat, Moyai or Aria. Chat SHALL be off through `enable_chat_ui: false` in
`config.yaml`. Aria's writes SHALL be refused like any KeyConnect-owned write on the admin host. Moyai SHALL NOT be
gated; a key it creates is a foreign key that reconcile blocks.

#### Scenario: Chat greyed out
- **WHEN** a seated admin opens the workspace switcher
- **THEN** Chat is disabled and a direct `/ui/chat/` URL returns to the home page

#### Scenario: Moyai key blocked by reconcile
- **WHEN** an admin completes Moyai quick connect and LiteLLM creates a virtual key for it
- **THEN** the next reconcile blocks that key, audits `reconcile.foreign_key_blocked` and raises an operator alert

#### Scenario: Aria cannot change KeyConnect data
- **WHEN** an admin asks the Aria agent to create a key or change a team budget
- **THEN** the gate refuses the write and the KeyConnect-owned data is unchanged
