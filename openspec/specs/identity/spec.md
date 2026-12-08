# identity Specification

## Purpose
Defines who a KeyConnect user is: human login through Keycloak, the user's group and admin role defined in Keycloak and resolved by KeyConnect from its synced membership store, groups as isolated tenants keyed by Keycloak group id with admins as the one cross-tenant reading exception, the mapping onto LiteLLM (groups as teams, admins only as LiteLLM users, member keys as team keys), how group changes propagate, and how API keys and other secrets are handled.

## Requirements

### Requirement: Keycloak is the identity provider for humans
KeyConnect SHALL authenticate people only through Keycloak over OIDC. Keycloak SHALL be the default identity provider and ship in the KeyConnect stack, and it MAY federate GitHub, Google or a company directory. KeyConnect SHALL NOT offer any other human sign-in method of its own. The login page, sessions and protocol details are defined in the web-security capability.

#### Scenario: Default install uses the bundled Keycloak
- **WHEN** an operator starts a fresh KeyConnect stack with default settings
- **THEN** human sign-in for the web client and the desktop app goes to the bundled Keycloak realm
- **AND** KeyConnect exposes no username or password form of its own

#### Scenario: Federated login
- **WHEN** the realm federates GitHub and a user picks "Continue with GitHub" on the Keycloak login page
- **THEN** the user is signed in to KeyConnect with the identity Keycloak returns

### Requirement: Group and admin role are resolved from the synced membership store
Groups and the `keyconnect-admin` role SHALL be defined in Keycloak. On every web, desktop and model request KeyConnect SHALL resolve the caller's group and role from its own synced membership store, updated by the Keycloak event listener and the 5-minute sync, and SHALL NOT take them from token claims or request parameters. The user's identity SHALL come from the validated token or API key.

#### Scenario: Admin role granted in Keycloak
- **WHEN** an admin gives user Ben the `keyconnect-admin` role in Keycloak and the event reaches keyconnect-api
- **THEN** KeyConnect treats Ben as an admin on his next request
- **AND** a user without that role in the membership store is treated as a member

#### Scenario: Group value in the request is ignored
- **WHEN** a member of "platform" sends a web request whose query names group "data"
- **THEN** KeyConnect uses the group "platform" from the membership store

#### Scenario: Stale group claim in a token is ignored
- **WHEN** Ana is moved from "platform" to "data" while her web session still holds an access token issued before the move
- **THEN** her next web or desktop API request is served for group "data" and returns no "platform" data

### Requirement: Tenants are keyed by Keycloak group id
KeyConnect SHALL key each tenant by its Keycloak group id, not its name. Renaming a group SHALL keep its members, accounts, keys, gifts, queue, usage history and LiteLLM team.

#### Scenario: Group renamed
- **WHEN** an admin renames group "platform" to "core" in Keycloak
- **THEN** after the event is applied the group shows as "core" with the same members, accounts, keys, gifts and usage history

### Requirement: Each member belongs to exactly one group
Each member SHALL have exactly one home group, which is the member's tenant: their only Keycloak group, or with two or more groups the one named by `keyconnect.homeGroup` (see "Home group and ask-only groups"). Nested subgroups SHALL NOT be used: membership in a subgroup and its parent counts as two groups. A member in no group, or in two or more groups without a valid home group, SHALL be denied with 403 and the message "Your account needs exactly one group", and SHALL get no accounts, models, sharing or usage data.

#### Scenario: Member signed in without a group
- **WHEN** a member who is in no Keycloak group calls `/api/web/accounts`
- **THEN** the response is 403 with "Your account needs exactly one group"
- **AND** no accounts, models, sharing or usage data are returned

#### Scenario: Member in two groups
- **WHEN** a member who is in groups "platform" and "data" and has no `keyconnect.homeGroup` calls any KeyConnect API route
- **THEN** the response is 403 with "Your account needs exactly one group"

#### Scenario: Member of a subgroup
- **WHEN** a member is in subgroup "platform/infra" and therefore also in its parent "platform", with no `keyconnect.homeGroup`
- **THEN** KeyConnect counts two groups and the response is 403 with "Your account needs exactly one group"

#### Scenario: Member in two groups with a home group
- **WHEN** a member in "platform" and "data" has `keyconnect.homeGroup` "/platform"
- **THEN** their routes answer as for a member of "platform" only, and "data" is ask-only

### Requirement: A user without exactly one group loses shared state
When a user ends up in no group, or in two or more groups without a valid home group, KeyConnect SHALL suspend the user's API keys, pause the user's own accounts and notify the user as their owner, end gifts the user gave and received, close the user's open asks and clear the user's queue and pins. This SHALL apply to members and admins alike. An admin in two or more groups without a home group SHALL still use KPI scope "all", while "me", "group" and other group-scoped routes SHALL answer 403 "Your account needs exactly one group". When a user only loses an ask-only group, only the gifts and asks between them and that group's members SHALL end.

#### Scenario: User removed from every group
- **WHEN** an admin removes Ana from her only group "platform"
- **THEN** Ana's API keys are suspended and model requests with them are rejected with 401
- **AND** her own Claude Max account is paused and she is notified
- **AND** her gifts given and received are ended, her open asks are closed and her queue is cleared

#### Scenario: User added to a second group
- **WHEN** Ana of "platform" is also added to "data" and has no `keyconnect.homeGroup`
- **THEN** Ana's API keys are suspended and her gifts, asks and queue are ended as for a user in no group

#### Scenario: Admin in two groups reads metrics
- **WHEN** an admin in groups "platform" and "data" without a home group requests usage with scope "group" and then with scope "all"
- **THEN** scope "group" answers 403 "Your account needs exactly one group"
- **AND** scope "all" returns usage for every group

#### Scenario: Ask-only group removed
- **WHEN** Ana (home "platform") is removed from her ask-only group "design" while Kenji of "design" gives her 10% and she gives Mei of "design" 5%
- **THEN** both gifts end and her open asks to "design" members close
- **AND** her keys, accounts and "platform" gifts are unchanged

### Requirement: Suspended keys are blocked in LiteLLM and restored with one group
KeyConnect SHALL suspend a key with LiteLLM `/key/block`, so it is rejected within 60 seconds on every LiteLLM replica, and lift it with `/key/unblock`. When the user is back in exactly one group, KeyConnect SHALL unblock the user's suspended keys and resume the user's paused own accounts; ended gifts and closed asks SHALL NOT come back. Spike 2.12 verified `/key/block` on the pinned LiteLLM version, so no delete-and-re-issue fallback exists.

#### Scenario: User back in one group
- **WHEN** Ana, suspended while in groups "platform" and "data", is removed from "data"
- **THEN** her keys are unblocked and model requests with them succeed again in "platform"
- **AND** her own accounts resume and her earlier gifts and asks stay ended

#### Scenario: Suspended key on every replica
- **WHEN** Ana's key "laptop" is suspended in a stack with 2 LiteLLM replicas
- **THEN** within 60 seconds model requests with "laptop" are rejected with 401 on both replicas

### Requirement: Groups are isolated tenants
Inside a group everyone SHALL see everyone: members, accounts, sharing and usage. A member SHALL never see another group's people, accounts or usage, except that members of a group and the users who have it as an ask-only group see each other's names and the accounts they can ask for. Model requests SHALL only use accounts of the caller's home group, plus gifts the caller received. There SHALL be no visibility settings and no other group-to-group grants. Enforcement on each request is defined in web-security.

#### Scenario: Member sees only their own group
- **WHEN** a member of group "platform" with no ask-only groups lists people or accounts
- **THEN** the result contains only people and accounts of "platform"

#### Scenario: Model request uses only the caller's group accounts
- **WHEN** a member of "platform" sends a model request with their API key and only group "data" has an account with free room for that model, not gifted to them
- **THEN** the request is not routed to the "data" account

#### Scenario: Ask-only visibility
- **WHEN** Ana (home "platform", ask-only "design") opens the ask picker
- **THEN** she sees "design" members' askable accounts, and "design" members see Ana's askable accounts, but neither sees the other group's usage

### Requirement: Admins read all groups in KeyConnect
A `keyconnect-admin` user SHALL be read-only in KeyConnect across groups: the "All groups" metrics scope. In the LiteLLM admin site the admin is `proxy_admin` and can write; drift is reconciled (see litellm-admin). An admin's own API keys, routing and sharing SHALL stay inside the admin's own group.

#### Scenario: Admin sees all groups
- **WHEN** a user with the `keyconnect-admin` role in group "platform" views usage
- **THEN** the user can choose "All groups" in addition to "platform"

#### Scenario: Admin requests route only in the admin's group
- **WHEN** an admin in group "platform" sends a model request and only group "data" has an account with free room
- **THEN** the request is not routed to the "data" account

#### Scenario: Admin edits in the LiteLLM admin site
- **WHEN** an admin deletes Ben's key "laptop" of group "data" in the LiteLLM admin site
- **THEN** LiteLLM accepts the deletion and KeyConnect marks "laptop" revoked at the next reconcile (no longer listed)

### Requirement: An admin without a group can only read all groups
An admin in no group SHALL get empty results with the message "You have no group" for usage scopes "me" and "group", SHALL be able to use scope "all", and SHALL NOT be able to create API keys or send model requests.

#### Scenario: Admin without a group reads metrics
- **WHEN** an admin in no group requests usage with scope "group" and then with scope "all"
- **THEN** scope "group" returns no data with "You have no group"
- **AND** scope "all" returns usage for every group

#### Scenario: Admin without a group creates a key
- **WHEN** an admin in no group tries to create an API key on the API access page
- **THEN** key creation is refused with 403 "Your account needs exactly one group"

### Requirement: Groups are mirrored into LiteLLM teams
KeyConnect SHALL mirror each Keycloak group, by group id, into exactly one LiteLLM team and keep teams in step with Keycloak. Members SHALL NOT be created as LiteLLM users. Sync timing and repair of edits are defined in litellm-admin.

#### Scenario: New group appears as a LiteLLM team
- **WHEN** an admin creates group "research" in Keycloak and adds member Ana to it
- **THEN** after the next sync LiteLLM has one team for "research"
- **AND** LiteLLM has no internal user for Ana

### Requirement: Deleting a group shuts its tenant down
When a Keycloak group is deleted, KeyConnect SHALL deny its members, suspend their API keys, end gifts and asks on the group's accounts, pause the group's accounts and notify each account owner once, with one notice listing all of that owner's paused accounts.

#### Scenario: Group deleted
- **WHEN** an admin deletes group "research" with members Ana and Ben and Ana's Claude Max account
- **THEN** Ana and Ben get 403 "Your account needs exactly one group" and their API keys are suspended
- **AND** Ana's account is paused, its gifts and asks end and Ana is notified

#### Scenario: One notice per owner
- **WHEN** a deleted group holds 2 accounts of Ana and 1 of Ben
- **THEN** Ana gets 1 notice listing her 2 paused accounts and Ben gets 1 notice

### Requirement: Only admins are LiteLLM internal users
Only `keyconnect-admin` users SHALL exist as LiteLLM internal users, with role `proxy_admin`, created and removed by sync, at most 5, taken as the first 5 admins by admin grant time. The sync SHALL create no LiteLLM user for a later admin and SHALL log it. The admin gate SHALL refuse `gateway.<domain>` to that admin with "LiteLLM admin seats are full", so LiteLLM never auto-creates a sixth user. That admin SHALL keep the KeyConnect admin role (All groups).

#### Scenario: Admin role removed
- **WHEN** an admin loses the `keyconnect-admin` role in Keycloak
- **THEN** after the next sync the matching LiteLLM internal user is removed

#### Scenario: Sixth admin refused in LiteLLM
- **WHEN** 5 admins exist and a sixth user is given the `keyconnect-admin` role
- **THEN** no LiteLLM internal user is created for the sixth user and the refusal is logged
- **AND** opening `https://gateway.<domain>/` as the sixth user is refused by the gate with "LiteLLM admin seats are full" and LiteLLM creates no user
- **AND** the sixth user can still choose "All groups" in the metrics

### Requirement: The admin role grants Keycloak realm management
The `keyconnect-admin` realm role SHALL be a composite that includes the `realm-management` roles of the `keyconnect` realm needed to manage people and groups (`manage-users`, `view-users`, `manage-groups`). Admins SHALL sign in to the Keycloak admin console at `kcadmin.<domain>` behind the admin gate. The realm export SHALL hold this composite role.

#### Scenario: Admin edits a group in the console
- **WHEN** an admin with the `keyconnect-admin` role opens `https://kcadmin.<domain>/` through the gate and adds Ben to group "data"
- **THEN** the console accepts the change without any extra role grant

#### Scenario: Fresh realm holds the composite role
- **WHEN** a fresh stack imports the realm export
- **THEN** the `keyconnect-admin` role includes `manage-users`, `view-users` and `manage-groups` of the `keyconnect` realm

### Requirement: Keycloak events reach KeyConnect only signed and internally
The Keycloak event listener SHALL call keyconnect-api `/internal/keycloak-events` only on the deployment's internal network, at the keyconnect-api address setting. Each call is signed with an HMAC over the body using a shared secret. keyconnect-api SHALL reject and log any call without a valid signature. Each accepted event SHALL only trigger a re-read of that user's current memberships and status from the Keycloak admin API, so a replayed event is harmless. The edge SHALL answer 404 for `/internal/*`.

#### Scenario: Replayed event is harmless
- **WHEN** a captured valid event "add Ana to platform" is replayed after Ana was moved to "data"
- **THEN** keyconnect-api re-reads Ana's memberships from Keycloak and Ana stays in "data"

#### Scenario: Unsigned event rejected
- **WHEN** a container on the internal network posts a group-change event to `/internal/keycloak-events` without a signature
- **THEN** keyconnect-api rejects it, logs the rejection and changes no membership

#### Scenario: Event path not reachable from outside
- **WHEN** a client on the internet requests `https://<domain>/internal/keycloak-events`
- **THEN** the edge answers 404

### Requirement: Group changes propagate immediately
On a Keycloak group change or user disable, delivered by the event listener with the 5-minute sync as backstop, KeyConnect SHALL update its membership store, move the user's API keys to the new team with LiteLLM `/key/update` and the new `team_id` (or revoke them on disable), end gifts given and received, close open asks, clear the user's queue and pins, and move the user's own accounts to the new group.

#### Scenario: Member moved to another group
- **WHEN** an admin moves member Ana from "platform" to "data" in Keycloak
- **THEN** Ana's keys are in the "data" team, her gifts given and received are ended, her open asks are closed, her queue and pins are cleared and her own accounts belong to "data"

#### Scenario: Conversation from the old group after a move
- **WHEN** Ana, moved from "platform" to "data", sends the next turn with a `previous_response_id` answered in "platform"
- **THEN** the gateway answers HTTP 409 `keyconnect_conversation_moved` ("This conversation started in another group. Start a new conversation."), the "platform" account receives nothing and no account cools down
- **AND** a new conversation from Ana is routed to an account of "data"

#### Scenario: Disabled user loses model access
- **WHEN** an admin disables user Ana in Keycloak
- **THEN** Ana's API keys are revoked and within 60 seconds model requests with them are rejected with 401 on every LiteLLM replica

#### Scenario: Missed event caught by the sync
- **WHEN** the event for a group change is lost
- **THEN** the change is applied by the next 5-minute sync

### Requirement: Model requests use the synced group membership
The routing strategy SHALL read group membership for model requests only from `redis-kc`, mirrored there by keyconnect-api on every membership change and rehydrated from Postgres at start; `/v1` SHALL never call keyconnect-api. The LiteLLM team on a key SHALL NOT be used for routing decisions. The mirror SHALL be updated within 10 seconds of a Keycloak event in normal operation and within 5 minutes in the worst case.

#### Scenario: Request right after a group move
- **WHEN** Ana is moved from "platform" to "data" and the event is delivered
- **THEN** within 10 seconds Ana's model requests are routed only to accounts of "data"

#### Scenario: Key team lags the membership store
- **WHEN** Ana's membership in `redis-kc` says "data" while her key still carries the "platform" team in LiteLLM
- **THEN** her model requests are routed only to accounts of "data"

### Requirement: API keys are LiteLLM team keys bound to one user
Each KeyConnect API key SHALL be exactly one LiteLLM virtual key of the team of the user's group, carrying `kc_user` metadata that names its owner. KeyConnect SHALL NOT replace LiteLLM key checking with custom authentication, so LiteLLM's admin site keeps working per key.

#### Scenario: Key created in the web client
- **WHEN** a signed-in member of "platform" creates an API key named "laptop" on the API access page
- **THEN** one LiteLLM virtual key exists for it in the "platform" team with `kc_user` set to that member
- **AND** requests made with it appear under that key in the LiteLLM admin site

#### Scenario: Model list follows the key's group
- **WHEN** a client calls `GET /v1/models` with a user's API key
- **THEN** the list served by keyconnect-api (see gateway-runtime) contains only models the accounts of that user's group can serve

### Requirement: API keys use the sk-kc- prefix when supported
KeyConnect SHALL request LiteLLM virtual key values with the prefix `sk-kc-`; spike 2.12 verified that the pinned LiteLLM version accepts custom key values, so no default-prefix fallback exists. The prefix shown in the clients SHALL match the issued key.

#### Scenario: Custom key values accepted
- **WHEN** the pinned LiteLLM version accepts custom key values and a user creates a key
- **THEN** the issued key starts with `sk-kc-`

### Requirement: Every API key has default request limits
Every API key SHALL be created with LiteLLM key limits of 120 requests per minute and at most 8 parallel requests, enforced by LiteLLM on top of plan concurrency. These rejections SHALL be classed as origin `litellm` and SHALL NOT set a cooldown on any account.

#### Scenario: Requests per minute exceeded
- **WHEN** a key sends its 121st request within one minute
- **THEN** LiteLLM rejects that request with 429
- **AND** no account is put into cooldown

#### Scenario: Parallel requests exceeded
- **WHEN** a key has 8 requests in flight and sends a ninth
- **THEN** LiteLLM rejects the ninth request with 429 before routing

### Requirement: API key secrets are shown once
The full API key SHALL be shown to its owner exactly once, at creation, with the advice to copy it now. Afterwards KeyConnect SHALL show only the key's prefix, name, models, last use and status, and SHALL NOT return the full key through any page or API. Keys SHALL be stored only in hashed or encrypted form.

#### Scenario: Key shown once
- **WHEN** a user creates a key
- **THEN** the full key starting with the issued prefix is shown with "Copy it now, it won't be shown again."
- **AND** reloading the API access page shows only the key prefix followed by an ellipsis

#### Scenario: No API returns a stored key
- **WHEN** any client asks the KeyConnect API for an existing key
- **THEN** the response contains the key prefix and metadata but never the full key

### Requirement: Users can revoke their API keys
A user SHALL be able to revoke any of their own active API keys. Revoking SHALL block the key in LiteLLM (`/key/block`) at once, invalidate LiteLLM's key cache and bust KeyConnect's 15-second `/key/info` cache on every keyconnect-api replica through Redis pub/sub, so the key stops working within 60 seconds everywhere; the key is then deleted in LiteLLM in the background (reconcile deletes leftovers). It SHALL leave the user's key list only after the block succeeded.

#### Scenario: Revoked key stops working on every replica
- **WHEN** a user revokes the key named "laptop" in a stack with 2 LiteLLM replicas
- **THEN** within 60 seconds model requests with that key are rejected with 401 on both replicas and `GET /v1/models` with it is rejected with 401
- **AND** "laptop" is no longer in the key list and LiteLLM no longer has the key

#### Scenario: Block fails during revocation
- **WHEN** a user revokes a key while LiteLLM answers `/key/block` with an error
- **THEN** the revocation fails with HTTP 503 and the key stays listed as "Active"

### Requirement: Revoked keys keep their record
KeyConnect SHALL keep a revoked key's row (name, hash, revoked time, status revoked) and its `key.revoke` audit event, so reconcile still recognises the key in LiteLLM and usage history stays attributed; KPIs read `request_events`, which carry the user, not the key. A revoked key's name MAY be used again.

#### Scenario: Usage of a revoked key stays attributed
- **WHEN** Ben revokes the key "laptop" after using it for requests
- **THEN** the key is not listed, the `key.revoke` audit event exists, and Ben's KPIs still count those requests

### Requirement: Secrets stay out of images, clients and responses
Provider credentials and API keys SHALL be encrypted at rest in KeyConnect's database and never returned by KeyConnect after creation. Deployment secrets (OIDC client secrets, database passwords, encryption keys, the event-listener HMAC secret, the benchmark key) SHALL come from the environment file or Docker secrets and SHALL NOT be built into images or installers. The desktop app SHALL hold no API keys.

#### Scenario: Image contains no secrets
- **WHEN** a released KeyConnect image or installer is inspected
- **THEN** it contains no OIDC client secret, database password, encryption key, HMAC secret or API key

#### Scenario: Provider credential not returned
- **WHEN** any client lists a user's connected subscription accounts
- **THEN** the response carries account metadata but no provider access or refresh token

### Requirement: LiteLLM master key is confined to two services
The LiteLLM master key SHALL be present only in the environment of the litellm and keyconnect-api services. No other container, client, response or log SHALL contain it.

#### Scenario: Master key only in two containers
- **WHEN** the environment of every running container in the stack is inspected
- **THEN** the LiteLLM master key appears only in litellm and keyconnect-api

### Requirement: Home group and ask-only groups
A user's Keycloak attribute `keyconnect.homeGroup` (a group path) SHALL name their home group when they are a member of it. Every other group they are a member of is then an ask-only group. The home group is the tenant for everything that depends on one group (API keys, own accounts, spare tokens, limits, KPIs). Without the attribute, or when it names a group the user is not in, the rules of "Each member belongs to exactly one group" apply unchanged.

#### Scenario: Home group set
- **WHEN** Ana is in "platform" and "design" and her `keyconnect.homeGroup` is "/platform"
- **THEN** her tenant is "platform", "design" is ask-only, and her keys, accounts and sharing stay active

#### Scenario: Attribute names a group she left
- **WHEN** Ana's `keyconnect.homeGroup` is "/design" but she is only in "platform" and "data"
- **THEN** she counts as a member of two groups and is denied with "Your account needs exactly one group"

#### Scenario: Home group changes
- **WHEN** an admin changes Ana's `keyconnect.homeGroup` from "/platform" to "/design"
- **THEN** it is handled as a group change (see "A user without exactly one group loses shared state" and share-requests "Group change ends sharing ties"): ties to "platform" end and "platform" becomes ask-only

### Requirement: Ask-only groups never give spare tokens
A user's model requests SHALL never use an ask-only group's spare tokens, and the user's own accounts SHALL never feed an ask-only group's spare tokens. Between a user and the members of their ask-only groups only asks and gifts are possible.

#### Scenario: No spare tokens across groups
- **WHEN** Ana's home group is "platform", "design" is ask-only, and only a "design" account has room for the model, shared with the group but not gifted to Ana
- **THEN** Ana's request is not routed to it

#### Scenario: Gift across groups
- **WHEN** Kenji of "design" gives Ana 10% of his "GPT Team"
- **THEN** Ana's requests can use it as a gift in her queue

### Requirement: External Keycloak prerequisites
KeyConnect SHALL run against a Keycloak it did not deploy when that Keycloak has:
- the `keyconnect-events` SPI jar and KeyConnect login theme of the same release;
- `/auth` as its relative path;
- a network path to keyconnect-api's internal address.

The `keyconnect` realm SHALL be applied by `realm-sync`. Preflight MUST fail when any prerequisite is missing.

#### Scenario: SPI missing
- **WHEN** the setup points at an external Keycloak that does not list `keyconnect-events` among its event listeners
- **THEN** preflight fails before start and names the missing listener and the doc page for installing it

#### Scenario: External Keycloak ready
- **WHEN** the external Keycloak has the SPI, theme and `/auth` path and `realm-sync` has run
- **THEN** sign-in, group events and the admin console on the Keycloak admin host work as with the bundled Keycloak
