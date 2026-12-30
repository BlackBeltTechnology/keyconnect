# identity Specification

## Purpose
Defines who a KeyConnect user is: human login through Keycloak, the user's group and roles kept in KeyConnect's own records (membership), groups as isolated tenants keyed by KeyConnect group id with admins as the one cross-tenant reading exception, the mapping onto LiteLLM (groups as teams, admins only as LiteLLM users, member keys as team keys), how group changes propagate, and how API keys and other secrets are handled.

## Requirements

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
- the KeyConnect login theme of the same release;
- `/auth` as its relative path.

The `keyconnect` realm SHALL be applied by `realm-sync`. Preflight MUST fail when any prerequisite is missing.

#### Scenario: SPI missing
- **WHEN** the setup points at an external Keycloak without the KeyConnect login theme
- **THEN** preflight fails before start and names the missing theme and the doc page for installing it

#### Scenario: External Keycloak ready
- **WHEN** the external Keycloak has the theme and `/auth` path and `realm-sync` has run
- **THEN** sign-in works as with the bundled Keycloak

### Requirement: The email is the sign-in name
Sign-up SHALL ask for email, first name, last name and password, and no username (Keycloak `registrationEmailAsUsername`,
brought to existing servers by realm-sync). An empty field SHALL read "Fill in every field.". A person who has another
username keeps it and SHALL sign in with it or their email, until their Keycloak profile is edited; then the email only.

#### Scenario: Sign-up
- **WHEN** Nora opens "Create your account"
- **THEN** there is no Username field, and she later signs in with her email

#### Scenario: Older account
- **WHEN** realm-sync updates a server where Ana's username is "ana"
- **THEN** she signs in with "ana" and with her email

### Requirement: Group admin role grants nothing in Keycloak
The `keyconnect-group-admin` role SHALL be a KeyConnect record (membership) and SHALL grant no Keycloak rights. Group
admin writes SHALL change only KeyConnect records, after keyconnect-api has checked the group admin's scope.

#### Scenario: Group admin in the Keycloak console
- **WHEN** group admin Kenji tries to open Keycloak's admin console
- **THEN** no public host serves it, and his Keycloak account has no admin rights

#### Scenario: Group admin write stays in KeyConnect
- **WHEN** Kenji removes an ask-only member of "design"
- **THEN** only KeyConnect's records change and Keycloak receives no call

### Requirement: Losing the group admin role or home group ends group admin rights
When a group admin loses the `keyconnect-group-admin` role or their home group changes, their group-admin rights SHALL end
in the same request. On a home group change KeyConnect SHALL remove the role and audit it, so a moved group admin never
becomes admin of the new group by accident. Invites and invite links they made SHALL stay valid until answered,
revoked or expired, listed as "Made by a former group admin".

#### Scenario: Home group changes
- **WHEN** a realm admin gives Kenji, group admin of "design", home group "platform"
- **THEN** his `keyconnect-group-admin` role is removed and audited in the same request, and his group-admin routes answer 403
- **AND** his pending invite to Ana for "design" can still be accepted
