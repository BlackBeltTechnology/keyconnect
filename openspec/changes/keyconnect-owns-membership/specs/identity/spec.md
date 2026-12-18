# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Group and admin role are resolved from the synced membership store`
- TO: `### Requirement: Group and roles are resolved from KeyConnect's membership records`

- FROM: `### Requirement: Tenants are keyed by Keycloak group id`
- TO: `### Requirement: Tenants are keyed by KeyConnect group id`

- FROM: `### Requirement: Each member belongs to exactly one group`
- TO: `### Requirement: Each member works in their home group`

- FROM: `### Requirement: A user without exactly one group loses shared state`
- TO: `### Requirement: A user without a home group loses shared state`

- FROM: `### Requirement: Suspended keys are blocked in LiteLLM and restored with one group`
- TO: `### Requirement: Suspended keys are blocked in LiteLLM and restored with a home group`

- FROM: `### Requirement: Model requests use the synced group membership`
- TO: `### Requirement: Model requests use the mirrored group membership`

## MODIFIED Requirements

### Requirement: Keycloak is the identity provider for humans
KeyConnect SHALL authenticate people only through Keycloak over OIDC. Keycloak SHALL be the default identity provider and ship in the KeyConnect stack, and it MAY federate GitHub, Google or a company directory. KeyConnect SHALL NOT offer any other human sign-in method of its own. Keycloak SHALL only authenticate; groups, roles and every authorization input are KeyConnect records (membership). The login page, sessions and protocol details are defined in the web-security capability.

#### Scenario: Default install uses the bundled Keycloak
- **WHEN** an operator starts a fresh KeyConnect stack with default settings
- **THEN** human sign-in for the web client and the desktop app goes to the bundled Keycloak realm
- **AND** KeyConnect exposes no username or password form of its own

#### Scenario: Federated login
- **WHEN** the realm federates GitHub and a user picks "Continue with GitHub" on the Keycloak login page
- **THEN** the user is signed in to KeyConnect with the identity Keycloak returns

### Requirement: Group and roles are resolved from KeyConnect's membership records
On every web, desktop and model request KeyConnect SHALL resolve the caller's home group, ask-only groups, roles and status from its own membership records (membership), and SHALL NOT take them from token claims, Keycloak or request parameters. The user's identity SHALL come from the validated token's subject or the API key.

#### Scenario: Admin role granted in Keycloak
- **WHEN** an operator gives Ben a realm role named `keyconnect-admin` in Keycloak's own console
- **THEN** KeyConnect still treats Ben as a member

#### Scenario: Admin role granted in the plugin
- **WHEN** a realm admin grants Ben `keyconnect-admin` in the plugin
- **THEN** KeyConnect treats Ben as an admin on his next request

#### Scenario: Group value in the request is ignored
- **WHEN** a member of "platform" sends a web request whose query names group "data"
- **THEN** KeyConnect uses the group "platform" from its records

#### Scenario: Stale group claim in a token is ignored
- **WHEN** Ana is moved from "platform" to "data" while her web session still holds an access token issued before the move
- **THEN** her next web or desktop API request is served for group "data" and returns no "platform" data

### Requirement: Tenants are keyed by KeyConnect group id
KeyConnect SHALL key each tenant by its KeyConnect group id, not its name. Renaming a group SHALL keep its members, accounts, keys, gifts, queue, usage history and LiteLLM team.

#### Scenario: Group renamed
- **WHEN** a realm admin renames group "platform" to "core" in the plugin
- **THEN** the group shows as "core" with the same members, accounts, keys, gifts and usage history

### Requirement: Each member works in their home group
Each member SHALL have at most one home group, which is the member's tenant (membership "Each member has one home group"). A member without a home group SHALL be denied with 403 and the message "You need an invite to join KeyConnect. Ask a group admin for an invite link.", and SHALL get no accounts, models, sharing or usage data.

#### Scenario: Member signed in without a group
- **WHEN** a member who has no home group calls `/api/web/accounts`
- **THEN** the response is 403 with "You need an invite to join KeyConnect. Ask a group admin for an invite link."
- **AND** no accounts, models, sharing or usage data are returned

#### Scenario: Member in two groups
- **WHEN** a member has home group "platform" and is an ask-only member of "data", and sends a model request
- **THEN** the request is routed only to accounts of "platform" (asks into "data" go through share-requests)

#### Scenario: Member of a subgroup
- **WHEN** an operator creates subgroup "platform/infra" in Keycloak and adds Ana to it
- **THEN** nothing changes in KeyConnect, because KeyConnect reads no Keycloak groups

#### Scenario: Member in two groups with a home group
- **WHEN** a member has home group "platform" and ask-only group "data"
- **THEN** their routes answer as for a member of "platform" only, and "data" is ask-only

### Requirement: A user without a home group loses shared state
When a user's home group is removed or deleted, or the user is suspended, KeyConnect SHALL suspend the user's API keys, pause the user's own accounts and notify the user as their owner, end gifts the user gave and received, close the user's open asks and clear the user's queue and pins. This SHALL apply to members and admins alike. An admin without a home group SHALL still use KPI scope "all"; KPI scopes "me" and "group" SHALL return no data ("You have no group", usage-kpis "Admin without a group") and other group-scoped routes SHALL answer 403. When a user only loses an ask-only group, only the gifts and asks between them and that group's members SHALL end.

#### Scenario: User removed from every group
- **WHEN** a realm admin removes Ana's home group "platform"
- **THEN** Ana's API keys are suspended and model requests with them are rejected with 401
- **AND** her own Claude Max account is paused and she is notified
- **AND** her gifts given and received are ended, her open asks are closed and her queue is cleared

#### Scenario: User added to a second group
- **WHEN** a realm admin adds Ana of "platform" to "data" as an ask-only member
- **THEN** Ana's keys, accounts and "platform" gifts are unchanged and she can ask "data" members

#### Scenario: Admin in two groups reads metrics
- **WHEN** an admin without a home group requests usage with scope "group" and then with scope "all"
- **THEN** scope "group" returns no data ("You have no group") and creating an API key answers 403
- **AND** scope "all" returns usage for every group

#### Scenario: Ask-only group removed
- **WHEN** Ana (home "platform") is removed from her ask-only group "design" while Kenji of "design" gives her 10% and she gives Mei of "design" 5%
- **THEN** both gifts end and her open asks to "design" members close
- **AND** her keys, accounts and "platform" gifts are unchanged

### Requirement: Suspended keys are blocked in LiteLLM and restored with a home group
KeyConnect SHALL suspend a key with LiteLLM `/key/block`, so it is rejected within 60 seconds on every LiteLLM replica, and lift it with `/key/unblock`. When the user has a home group again and is not suspended, KeyConnect SHALL unblock the user's suspended keys and resume the user's paused own accounts; ended gifts and closed asks SHALL NOT come back.

#### Scenario: User back in one group
- **WHEN** Ana, whose home group was removed, gets home group "platform" again
- **THEN** her keys are unblocked and model requests with them succeed again in "platform"
- **AND** her own accounts resume and her earlier gifts and asks stay ended

#### Scenario: Suspended key on every replica
- **WHEN** Ana's key "laptop" is suspended in a stack with 2 LiteLLM replicas
- **THEN** within 60 seconds model requests with "laptop" are rejected with 401 on both replicas

### Requirement: Admins read all groups in KeyConnect
A `keyconnect-admin` user SHALL be read-only in KeyConnect's web client and desktop app across groups (the "All groups" metrics scope) and SHALL write KeyConnect state through the plugin (admin-plugin). In the LiteLLM admin site the admin is `proxy_admin` and can write; drift is reconciled (see litellm-admin). An admin's own API keys, routing and sharing SHALL stay inside the admin's home group.

#### Scenario: Admin sees all groups
- **WHEN** a user with the `keyconnect-admin` role and home group "platform" views usage
- **THEN** the user can choose "All groups" in addition to "platform"

#### Scenario: Admin requests route only in the admin's group
- **WHEN** an admin with home group "platform" sends a model request and only group "data" has an account with free room
- **THEN** the request is not routed to the "data" account

#### Scenario: Admin edits in the LiteLLM admin site
- **WHEN** an admin deletes Ben's key "laptop" of group "data" in the LiteLLM admin site
- **THEN** LiteLLM accepts the deletion and KeyConnect marks "laptop" revoked at the next reconcile (no longer listed)

### Requirement: Groups are mirrored into LiteLLM teams
KeyConnect SHALL mirror each KeyConnect group, by group id, into exactly one LiteLLM team and keep teams in step on every group change. Members SHALL NOT be created as LiteLLM users. Repair of edits made in LiteLLM is defined in litellm-admin.

#### Scenario: New group appears as a LiteLLM team
- **WHEN** a realm admin creates group "research" in the plugin and adds member Ana to it
- **THEN** within 10 seconds LiteLLM has one team for "research"
- **AND** LiteLLM has no internal user for Ana

### Requirement: Deleting a group shuts its tenant down
When a realm admin deletes a group, KeyConnect SHALL remove its members' home group, suspend their API keys, end gifts and asks on the group's accounts, pause the group's accounts and notify each account owner once, with one notice listing all of that owner's paused accounts. The plugin SHALL ask for confirmation naming the number of members and accounts.

#### Scenario: Group deleted
- **WHEN** a realm admin deletes group "research" with members Ana and Ben and Ana's Claude Max account
- **THEN** Ana and Ben get 403 "You need an invite to join KeyConnect. Ask a group admin for an invite link." and their API keys are suspended
- **AND** Ana's account is paused, its gifts and asks end and Ana is notified

#### Scenario: One notice per owner
- **WHEN** a deleted group holds 2 accounts of Ana and 1 of Ben
- **THEN** Ana gets 1 notice listing her 2 paused accounts and Ben gets 1 notice

### Requirement: Only admins are LiteLLM internal users
Only `keyconnect-admin` users SHALL exist as LiteLLM internal users, with role `proxy_admin`, created and removed by KeyConnect when the role changes, at most 5, taken as the first 5 admins by admin grant time. KeyConnect SHALL create no LiteLLM user for a later admin and SHALL log it. The admin gate SHALL refuse `gateway.<domain>` to that admin with "LiteLLM admin seats are full", so LiteLLM never auto-creates a sixth user. That admin SHALL keep the KeyConnect admin role (All groups).

#### Scenario: Admin role removed
- **WHEN** a realm admin removes another admin's `keyconnect-admin` role in the plugin
- **THEN** the matching LiteLLM internal user is removed

#### Scenario: Sixth admin refused in LiteLLM
- **WHEN** 5 admins exist and a sixth user is given the `keyconnect-admin` role
- **THEN** no LiteLLM internal user is created for the sixth user and the refusal is logged
- **AND** opening `https://gateway.<domain>/` as the sixth user is refused by the gate with "LiteLLM admin seats are full" and LiteLLM creates no user
- **AND** the sixth user can still choose "All groups" in the metrics

### Requirement: Group changes propagate immediately
On a home group change, group deletion or suspension, KeyConnect SHALL, in the request that makes the change, update its membership records, move the user's API keys to the new team with LiteLLM `/key/update` and the new `team_id` (or block them on suspension), end gifts given and received, close open asks, clear the user's queue and pins, and move the user's own accounts to the new group (membership).

#### Scenario: Member moved to another group
- **WHEN** a realm admin moves member Ana from "platform" to "data" in the plugin
- **THEN** Ana's keys are in the "data" team, her gifts given and received are ended, her open asks are closed, her queue and pins are cleared and her own accounts belong to "data"

#### Scenario: Conversation from the old group after a move
- **WHEN** Ana, moved from "platform" to "data", sends the next turn with a `previous_response_id` answered in "platform"
- **THEN** the gateway answers HTTP 409 `keyconnect_conversation_moved` ("This conversation started in another group. Start a new conversation."), the "platform" account receives nothing and no account cools down
- **AND** a new conversation from Ana is routed to an account of "data"

#### Scenario: Disabled user loses model access
- **WHEN** a realm admin suspends Ana in the plugin
- **THEN** Ana's API keys are blocked and within 60 seconds model requests with them are rejected with 401 on every LiteLLM replica

#### Scenario: Missed event caught by the sync
- **WHEN** keyconnect-api restarts right after committing a group change, before `redis-kc` was updated (no Keycloak event or sync exists any more)
- **THEN** the change is in Postgres and `redis-kc` is rehydrated from it at start, so no change is lost

### Requirement: Model requests use the mirrored group membership
The routing strategy SHALL read group membership for model requests only from `redis-kc`, written by keyconnect-api in the request that changes membership and rehydrated from Postgres at start; `/v1` SHALL never call keyconnect-api. The LiteLLM team on a key SHALL NOT be used for routing decisions.

#### Scenario: Request right after a group move
- **WHEN** a realm admin moves Ana from "platform" to "data" and the plugin shows the change saved
- **THEN** Ana's next model request is routed only to accounts of "data"

#### Scenario: Key team lags the membership store
- **WHEN** Ana's membership in `redis-kc` says "data" while her key still carries the "platform" team in LiteLLM
- **THEN** her model requests are routed only to accounts of "data"

### Requirement: Home group and ask-only groups
A user's home group and ask-only groups SHALL be KeyConnect membership records (membership). The home group is the tenant for everything that depends on one group (API keys, own accounts, spare tokens, limits, KPIs); every other group the user belongs to is ask-only.

#### Scenario: Home group set
- **WHEN** Ana's home group is "platform" and she is an ask-only member of "design"
- **THEN** her tenant is "platform", "design" is ask-only, and her keys, accounts and sharing stay active

#### Scenario: Attribute names a group she left
- **WHEN** an operator sets a `keyconnect.homeGroup` attribute on Ana in Keycloak
- **THEN** KeyConnect ignores it

#### Scenario: Home group changes
- **WHEN** a realm admin changes Ana's home group from "platform" to "design"
- **THEN** it is handled as a group change (see "A user without a home group loses shared state" and share-requests "Group change ends sharing ties"): ties to "platform" end

### Requirement: External Keycloak prerequisites
KeyConnect SHALL run against a Keycloak it did not deploy when that Keycloak has:
- the KeyConnect login theme of the same release;
- `/auth` as its relative path.

The `keyconnect` realm SHALL be applied by `realm-sync`. Preflight MUST fail when any prerequisite is missing.

#### Scenario: SPI missing
- **WHEN** the setup points at an external Keycloak without the KeyConnect login theme
- **THEN** preflight fails before start and names the missing theme and the doc page for installing it

#### Scenario: External Keycloak ready
- **WHEN** the external Keycloak has the theme and `/auth` path and `realm-sync` has run
- **THEN** sign-in works as with the bundled Keycloak

## REMOVED Requirements

### Requirement: The admin role grants Keycloak realm management
**Reason**: Admins manage people and groups in the KeyConnect plugin; KeyConnect roles grant nothing in Keycloak.
**Migration**: The realm export drops the composite role; operators use Keycloak's own admin console only from the
internal network for Keycloak settings.

### Requirement: Keycloak events reach KeyConnect only signed and internally
**Reason**: KeyConnect no longer reads group or role changes from Keycloak.
**Migration**: The `keyconnect-events` SPI and `/internal/keycloak-events` are removed; membership changes happen in
KeyConnect and apply in the same request.
