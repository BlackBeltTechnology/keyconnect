# identity Specification

## Purpose
Defines who a KeyConnect user is: human login through Keycloak, the user's group and admin role taken from the Keycloak token, groups as isolated tenants, the mapping of users, groups and API keys onto LiteLLM users, teams and virtual keys, and how API keys and other secrets are handled.

## ADDED Requirements

### Requirement: Keycloak is the identity provider for humans
KeyConnect SHALL authenticate people only through Keycloak over OIDC. Keycloak SHALL be the default identity provider and ship in the KeyConnect stack, and it MAY federate GitHub, Google or a company directory. KeyConnect SHALL NOT offer any other human sign-in method of its own. The login page, sessions and protocol details are defined in the web-security capability.

#### Scenario: Default install uses the bundled Keycloak
- **WHEN** an operator starts a fresh KeyConnect stack with default settings
- **THEN** human sign-in for the web client and the desktop app goes to the bundled Keycloak realm
- **AND** KeyConnect exposes no username or password form of its own

#### Scenario: Federated login
- **WHEN** the realm federates GitHub and a user picks "Continue with GitHub" on the Keycloak login page
- **THEN** the user is signed in to KeyConnect with the identity Keycloak returns

### Requirement: Group and admin role come only from the Keycloak token
KeyConnect SHALL take a user's identity, group and admin role from the validated Keycloak token on every request. KeyConnect SHALL store no group membership or role of its own. The admin role SHALL be the Keycloak `keyconnect-admin` role.

#### Scenario: Group change in Keycloak takes effect without a KeyConnect edit
- **WHEN** an admin moves user Ana from group "platform" to group "data" in Keycloak and Ana signs in again
- **THEN** KeyConnect treats Ana as a member of "data" only
- **AND** no KeyConnect setting had to be changed

#### Scenario: Admin role granted in Keycloak
- **WHEN** a user's token carries the `keyconnect-admin` role
- **THEN** KeyConnect treats the user as an admin
- **AND** a user whose token lacks that role is treated as a member

### Requirement: Each user belongs to exactly one group
Each user SHALL belong to exactly one Keycloak group, which is the user's tenant. A user with no group SHALL get no access to accounts, sharing or usage and SHALL be told to ask a KeyConnect admin to add them to a group.

#### Scenario: Signed in without a group
- **WHEN** a user who is in no Keycloak group signs in
- **THEN** KeyConnect gives the user no accounts, models, sharing or usage data
- **AND** the user sees that they must ask their KeyConnect admin to add them to a group

### Requirement: Groups are isolated tenants
Inside a group everyone SHALL see everyone: members, accounts, sharing and usage. Nothing SHALL cross groups: a member SHALL never see another group's people, accounts or usage, and model requests SHALL only use accounts of the caller's group. There SHALL be no visibility settings and no group-to-group grants. Admins SHALL see all groups. Enforcement on each request is defined in web-security.

#### Scenario: Member sees only their own group
- **WHEN** a member of group "platform" lists people or accounts
- **THEN** the result contains only people and accounts of "platform"

#### Scenario: Model request uses only the caller's group accounts
- **WHEN** a member of "platform" sends a model request with their API key and only group "data" has an account with free room for that model
- **THEN** the request is not routed to the "data" account

#### Scenario: Admin sees all groups
- **WHEN** a user with the `keyconnect-admin` role views usage
- **THEN** the user can choose "All groups" in addition to their own group

### Requirement: Users and groups are mirrored into LiteLLM
KeyConnect SHALL mirror each Keycloak user into a LiteLLM user and each Keycloak group into one LiteLLM team, and keep them in step with Keycloak at each sync. A user removed or disabled in Keycloak SHALL lose model access through KeyConnect at the next sync. Sync timing and repair of edits are defined in litellm-admin.

#### Scenario: New group appears as a LiteLLM team
- **WHEN** an admin creates group "research" in Keycloak and adds a user to it
- **THEN** after the next sync LiteLLM has one team for "research" with that user as a member

#### Scenario: Disabled user loses model access
- **WHEN** an admin disables user Ana in Keycloak
- **THEN** after the next sync requests with Ana's API keys are rejected with 401

### Requirement: API keys are LiteLLM virtual keys bound to one user
Each KeyConnect API key SHALL be exactly one LiteLLM virtual key, owned by one user and placed in that user's group team. KeyConnect SHALL NOT replace LiteLLM key checking with custom authentication, so LiteLLM spend logs, budgets and its admin site keep working per key.

#### Scenario: Key created in the web client
- **WHEN** a signed-in user creates an API key named "laptop" on the API access page
- **THEN** one LiteLLM virtual key exists for it, owned by that user and in that user's group team
- **AND** spend for requests made with it appears under that key in LiteLLM

#### Scenario: Model list follows the key's group
- **WHEN** a client calls `/v1/models` with a user's API key
- **THEN** the list contains only models the accounts of that user's group can serve

### Requirement: API key secrets are shown once
The full API key SHALL be shown to its owner exactly once, at creation, with the advice to copy it now. Afterwards KeyConnect SHALL show only the key's prefix, name, models, last use and status, and SHALL NOT return the full key through any page or API. Keys SHALL be stored only in hashed or encrypted form.

#### Scenario: Key shown once
- **WHEN** a user creates a key
- **THEN** the full key starting with `kc_live_` is shown with "Copy it now, it won't be shown again."
- **AND** reloading the API access page shows only the key prefix followed by an ellipsis

#### Scenario: No API returns a stored key
- **WHEN** any client asks the KeyConnect API for an existing key
- **THEN** the response contains the key prefix and metadata but never the full key

### Requirement: Users can revoke their API keys
A user SHALL be able to revoke any of their own active API keys. A revoked key SHALL stop working immediately and remain listed with status "Revoked".

#### Scenario: Revoked key stops working now
- **WHEN** a user revokes the key named "laptop"
- **THEN** the next model request with that key is rejected with 401
- **AND** the key list shows "laptop" with status "Revoked" and no Revoke button

### Requirement: Secrets stay out of images, clients and responses
Provider credentials and API keys SHALL be encrypted at rest and never returned after creation. Deployment secrets (OIDC client secrets, database passwords, encryption keys, the benchmark key) SHALL come from the environment file or Docker secrets and SHALL NOT be built into images or installers. The desktop app SHALL hold no API keys.

#### Scenario: Image contains no secrets
- **WHEN** a released KeyConnect image or installer is inspected
- **THEN** it contains no OIDC client secret, database password, encryption key or API key

#### Scenario: Provider credential not returned
- **WHEN** any client lists a user's connected subscription accounts
- **THEN** the response carries account metadata but no provider access or refresh token
