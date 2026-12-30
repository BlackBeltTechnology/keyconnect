# membership Specification

## Purpose
KeyConnect's own record of people, groups, memberships and roles. Keycloak only proves who a person is; every
authorization input is a KeyConnect record that realm admins and group admins change through audited KeyConnect
routes.

## Requirements

### Requirement: Keycloak only authenticates
KeyConnect SHALL use Keycloak only for accounts: signing people in and out (OIDC), ending a person's sessions, and,
when a realm admin adds a person, creating that Keycloak user with a verified email and a temporary password.
KeyConnect SHALL NOT read groups, roles or attributes from Keycloak, SHALL NOT write any of them to Keycloak, and SHALL
NOT accept a group or role from a token claim. Changes made in Keycloak's own admin console SHALL have no effect on KeyConnect
authorization.

#### Scenario: Role added in Keycloak has no effect
- **WHEN** an operator gives Ben a realm role named `keyconnect-admin` in Keycloak's console
- **THEN** Ben is still a member in KeyConnect and the "All groups" scope answers 403

#### Scenario: Person added with a temporary password
- **WHEN** a realm admin adds Nina with a temporary password
- **THEN** KeyConnect creates a Keycloak user with her verified email and a temporary password, and writes no group, role or attribute to Keycloak

#### Scenario: Group claim in a token ignored
- **WHEN** Ana's ID token carries a `groups` claim with "data" while her KeyConnect home group is "platform"
- **THEN** her requests are served for "platform"

### Requirement: Users are created at first sign-in
At each sign-in KeyConnect SHALL create or update its user record keyed by Keycloak's subject id, with the name, the email
and whether Keycloak reports that email verified. An email typed at sign-up is not verified and SHALL grant nothing. The user record SHALL be the only identity KeyConnect authorizes.

#### Scenario: First sign-in
- **WHEN** Lea signs in for the first time with a verified email
- **THEN** KeyConnect has a user for Lea's subject id with her email and name, and no group and no role

#### Scenario: Unverified email
- **WHEN** a person signs in whose email Keycloak has not verified
- **THEN** KeyConnect stores the email as not confirmed, shows it as "(not confirmed)", and it gives no role or access

#### Scenario: Email changed in Keycloak
- **WHEN** Ana changes her email in Keycloak and signs in again
- **THEN** her KeyConnect user keeps the same id, groups and roles and shows the new email

### Requirement: People join by an admin adding them or by an invite
A person SHALL get a home group only when a realm admin adds them with a temporary password (admin-plugin "Add
people"), when they accept a group's invite link or email invite, or when a realm admin sets it in the person drawer.
The first realm admin gets one by creating the first group.

#### Scenario: Added by a realm admin
- **WHEN** a realm admin adds Nina with nina.berg@northwind.dev, home group "design" and a temporary password
- **THEN** Nina can sign in at once with that password, must choose her own password at the first sign-in, and her first request is served for "design"

#### Scenario: Joined through an invite
- **WHEN** a person who signed up without an invite then opens an invite link for "data" and joins
- **THEN** their home group is "data" and their next request is served for "data"

### Requirement: No group, no data
A signed-in user without a home group SHALL get no data: the web client and group-scoped routes SHALL say "You need an
invite to join KeyConnect. Ask a group admin for an invite link." The plugin SHALL NOT list such users.

#### Scenario: Signed up without an invite
- **WHEN** a person creates a Keycloak account and signs in without an invite
- **THEN** the web client shows "You need an invite to join KeyConnect. Ask a group admin for an invite link.", every group-scoped API route answers 403, and the plugin's People page does not list them

### Requirement: Groups are KeyConnect records
Groups SHALL be KeyConnect records with a KeyConnect id and a unique name. Realm admins SHALL create, rename and delete
groups in the plugin. Renaming SHALL keep members, accounts, keys, gifts, queue, usage history and the LiteLLM team.

#### Scenario: Group created
- **WHEN** a realm admin creates group "research" in the plugin
- **THEN** "research" exists with no members, and LiteLLM has one team for it within 10 seconds

#### Scenario: Group renamed
- **WHEN** a realm admin renames "platform" to "core"
- **THEN** "core" has the same members, accounts, keys, gifts, usage history and LiteLLM team

#### Scenario: Duplicate name
- **WHEN** a realm admin creates a group named "data" while "data" exists
- **THEN** the plugin refuses it with "A group named data already exists"

### Requirement: Each member has one home group
A user SHALL have at most one home group, which is their tenant for API keys, own accounts, spare tokens, limits and
KPIs, and any number of ask-only groups. Only a realm admin SHALL set or change a home group. A user SHALL NOT be both a
home and an ask-only member of the same group.

#### Scenario: Home group set
- **WHEN** a realm admin sets Ana's home group to "platform" and adds "design" as ask-only
- **THEN** Ana's tenant is "platform" and "design" is ask-only

#### Scenario: Second home group refused
- **WHEN** a request tries to give Ana a second home group "data" while "platform" is her home group
- **THEN** it is refused and Ana's home group stays "platform"

### Requirement: Home group change ends ties and moves keys and accounts
When a realm admin changes a user's home group, KeyConnect SHALL, in the same request, move the user's API keys to the
new group's LiteLLM team, end gifts given and received, close open asks, clear the user's queue and pins, and move the
user's own accounts to the new group. Removing the home group SHALL suspend the user's keys and pause their own accounts
until a home group is set again.

#### Scenario: Ana moves group
- **WHEN** a realm admin moves Ana from "platform" to "data"
- **THEN** her keys are in the "data" team, her gifts and asks end, her queue is cleared and her own accounts belong to "data"

#### Scenario: Home group removed
- **WHEN** a realm admin removes Ana's home group
- **THEN** her keys are blocked within 60 seconds on every LiteLLM replica, her own accounts pause and she is notified
- **AND** when a home group is set again her keys are unblocked and her accounts resume, while ended gifts and asks stay ended

#### Scenario: Conversation from the old group
- **WHEN** Ana, moved from "platform" to "data", sends a turn with a `previous_response_id` answered in "platform"
- **THEN** the gateway answers 409 `keyconnect_conversation_moved` and a new conversation routes to "data"

### Requirement: Ask-only memberships
A realm admin SHALL be able to add and remove ask-only memberships for any user; a group admin SHALL manage ask-only
members of their own group (group-administration). Removing an ask-only membership SHALL end only the gifts and asks
between the user and that group's members.

#### Scenario: Ask-only membership removed
- **WHEN** a realm admin removes Ana's ask-only membership in "design" while Kenji of "design" gives her 10%
- **THEN** that gift ends and her "platform" state is unchanged

### Requirement: Roles are KeyConnect records
The roles `keyconnect-admin` (realm admin) and `keyconnect-group-admin` (group admin of the holder's home group) SHALL be
KeyConnect records with who granted them and when. Realm admins SHALL grant and remove both roles in the plugin. No
change SHALL leave KeyConnect without an active realm admin: removing the last admin's role and suspending the last
admin SHALL be refused.

#### Scenario: Admin role granted
- **WHEN** realm admin Ben grants Ana `keyconnect-admin` in the plugin
- **THEN** Ana's next request is treated as an admin's and the audit log shows the grant by Ben

#### Scenario: Last admin
- **WHEN** Ben, the only realm admin, removes his own admin role
- **THEN** the plugin refuses it with "Appoint another admin first"

#### Scenario: Last admin suspends himself
- **WHEN** Ben, the only realm admin, suspends himself
- **THEN** the plugin refuses it with "Appoint another admin first"

#### Scenario: Group admin moved
- **WHEN** Kenji, group admin of "design", gets home group "platform"
- **THEN** his `keyconnect-group-admin` role ends in the same request and is audited

### Requirement: Suspension
A realm admin SHALL be able to suspend and restore a user. A suspended user's keys SHALL be blocked within 60 seconds on
every LiteLLM replica, their own accounts paused, their gifts and asks ended, their web and desktop sessions ended and
the admin gate refused. Restoring SHALL unblock keys and resume accounts; ended gifts and asks SHALL stay ended. A
suspended user who signs in SHALL see "Your access is suspended".

#### Scenario: Leaver suspended
- **WHEN** a realm admin suspends Bob
- **THEN** within 60 seconds Bob's keys get 401, his desktop app is signed out, and his web client shows "Your access is suspended" after sign-in

#### Scenario: Restored
- **WHEN** a realm admin restores Bob 3 days later
- **THEN** his keys work again and his own accounts resume

### Requirement: Membership changes apply at once
Every membership, role, rule and suspension change SHALL be committed with its audit event in one transaction, and the
routing state in `redis-kc` SHALL be updated before the request answers. An effect that fails after the commit (LiteLLM
or `redis-kc` unreachable) SHALL be retried by the 5-minute reconcile loop from KeyConnect's records; the change itself
stands. There SHALL be no periodic membership sync from Keycloak.

#### Scenario: LiteLLM down during a suspension
- **WHEN** a realm admin suspends Bob while LiteLLM's management API is unreachable
- **THEN** the plugin shows Bob suspended, his web and gateway requests are refused at once from KeyConnect's records, and the next reconcile run blocks his keys in LiteLLM

#### Scenario: Move takes effect on the next request
- **WHEN** a realm admin moves Ana from "platform" to "data" and Ana sends a model request right after the answer
- **THEN** the request is routed only to accounts of "data"

### Requirement: First realm admin from configuration
When no active `keyconnect-admin` exists, the first sign-in with a verified email equal (case-insensitive) to the
setting `KEYCONNECT_FIRST_ADMIN_EMAIL` SHALL get `keyconnect-admin` (and be restored if suspended), audited with source
"configuration". While an active realm admin exists the setting SHALL have no effect.

#### Scenario: First admin
- **WHEN** a fresh install has `KEYCONNECT_FIRST_ADMIN_EMAIL=alice@example.com` and Alice signs in with that verified email
- **THEN** Alice is a realm admin and the audit log shows the grant with source "configuration"

#### Scenario: Every admin suspended
- **WHEN** the only admins were suspended by a database restore and alice@example.com, the configured email, signs in
- **THEN** Alice is an active realm admin again and the audit log shows source "configuration"

#### Scenario: Setting ignored later
- **WHEN** a realm admin exists and another person signs in with the configured email
- **THEN** that person gets no role

#### Scenario: Unverified email does not match
- **WHEN** someone signs in with the configured email before verifying it
- **THEN** they get no role

### Requirement: Upgrade keeps everyone's access
On upgrade from a release that mirrored Keycloak groups, KeyConnect SHALL turn its existing records into the source in
one database migration, with no Keycloak read: group ids, members, home groups, admins (with their seat order), group
admins and sharing rules SHALL be kept, disabled users SHALL become suspended, and users in several groups without a
home group SHALL get none and be named in the migration report.

#### Scenario: Upgrade keeps groups and admins
- **WHEN** a 0.4 install with groups "platform" and "data", their members and two admins is upgraded
- **THEN** both groups exist with the same ids and members, both admins keep their seats in the same order, and LiteLLM teams are unchanged

#### Scenario: Disabled leaver stays blocked
- **WHEN** Bob was disabled in Keycloak before the upgrade
- **THEN** after the upgrade Bob is suspended and his keys stay blocked

#### Scenario: Ambiguous user
- **WHEN** Priya was in "platform" and "data" without `keyconnect.homeGroup`
- **THEN** she has no home group after the upgrade and the migration report names her

### Requirement: Membership writes are authorized and audited
Every membership, role, group and suspension write SHALL be authorized in keyconnect-api from KeyConnect's records
(realm admin for any group, group admin only for their own group where group-administration allows it), SHALL be
rate-limited, and SHALL write an audit event with actor, source, before and after.

#### Scenario: Group admin sets a home group
- **WHEN** group admin Ana calls the home-group route for Lea
- **THEN** the response is 403 and nothing changes

#### Scenario: Audit of a role grant
- **WHEN** Ben grants Kenji `keyconnect-group-admin` of "design"
- **THEN** the audit log shows Ben, source "LiteLLM plugin", before "member" and after "group admin of design"
