# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: KeyConnect has no admin pages and no admin links`
- TO: `### Requirement: Admin pages live in the LiteLLM plugin`

## MODIFIED Requirements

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

## ADDED Requirements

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
