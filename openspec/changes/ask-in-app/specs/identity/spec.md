# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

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
