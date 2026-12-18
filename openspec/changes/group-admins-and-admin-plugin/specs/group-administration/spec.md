# Spec Delta

## Purpose

Let a group admin run their own group: add people, invite existing users as ask-only members, share invite links, and tune the group's
spare-token order and default limit within bounds the realm admin sets, without realm-wide rights.

## ADDED Requirements

### Requirement: Group admin role scoped to the home group
A user with the KeyConnect role `keyconnect-group-admin` (membership) SHALL be the group admin of their home group only,
resolved from KeyConnect's records. A group MAY have several group admins. A group admin without a home group SHALL have
no group-admin rights. Group admin rights SHALL NOT extend to ask-only groups or any other group.

#### Scenario: Group admin of platform
- **WHEN** Ana has the `keyconnect-group-admin` role and her home group is "platform"
- **THEN** she sees "My group" for "platform" in the web client and can manage "platform" only

#### Scenario: Ask-only group not administered
- **WHEN** Ana (home "platform", ask-only "design") calls a group-admin route naming "design"
- **THEN** the response is 403 and nothing in "design" changes

#### Scenario: Role without a home group
- **WHEN** a user with `keyconnect-group-admin` has no home group
- **THEN** every group-admin route answers 403 "You need an invite to join KeyConnect. Ask a group admin for an invite link."

### Requirement: Group admin adds a new user
A group admin SHALL be able to add a person by email. KeyConnect SHALL email them a personal join link for the admin's
group (as home group) at `/join/<token>`, valid 7 days or the realm's invite link maximum if shorter. KeyConnect SHALL NOT create Keycloak users: the person signs up or signs in on
Keycloak's page with that email, and the join completes when the verified email matches. Without email delivery
configured, the group admin gets the personal link to send themselves.

#### Scenario: New user with email configured
- **WHEN** group admin Ana of "platform" adds "lea@example.com" (Lea Roth) and email is configured
- **THEN** Lea receives "Ana invited you to platform on KeyConnect" with a join link, and Ana sees "Lea Roth was invited. She joins when she signs up with this email."
- **AND** after Lea signs up with the verified email "lea@example.com" and opens the link, her home group is "platform"

#### Scenario: New user without email
- **WHEN** email is not configured and Ana adds Lea
- **THEN** Ana sees Lea's personal join link once with "Copy" and "Send this to Lea. It works only for lea@example.com."
- **AND** the link is never shown again or stored readable

#### Scenario: Email already used
- **WHEN** Ana adds "ben@example.com" and a KeyConnect user with that verified email has a home group
- **THEN** no join link is made and Ana is offered "Invite Ben as an ask-only member" instead

#### Scenario: Link used with another email
- **WHEN** someone signed in as "mallory@example.com" opens Lea's personal join link
- **THEN** they see "This invite is for another email address" and nobody joins

### Requirement: Group admin invites an existing user as ask-only member
A group admin SHALL be able to invite an existing user, found by exact email, to their group as an ask-only member.
The invited user SHALL be added only after they accept. An invite SHALL expire after 7 days. A user who is already a
member of the group SHALL NOT be invited.

#### Scenario: Invite sent
- **WHEN** group admin Kenji of "design" invites "ana@example.com", whose home group is "platform"
- **THEN** Ana's web client shows "Kenji invites you to join design as an ask-only member" with "Join" and "No thanks"
- **AND** Kenji's member list shows Ana as "Invited"

#### Scenario: Invite accepted
- **WHEN** Ana clicks "Join"
- **THEN** Ana is a member of "design", her home group stays "platform", and her keys, accounts and gifts are unchanged

#### Scenario: Invite declined or expired
- **WHEN** Ana clicks "No thanks", or 7 days pass without an answer
- **THEN** Ana is not added and Kenji sees the invite as "Declined" or "Expired" and may invite again after 24 hours

#### Scenario: Already a member
- **WHEN** Kenji invites a user who is already in "design"
- **THEN** the server rejects it with "Already in design"

### Requirement: Accepting an invite never leaves a user without a home group
When an invited user without a home group accepts an invite, the invite's group SHALL become their home group; a user
with a home group SHALL join as an ask-only member. Both SHALL be one KeyConnect transaction with the audit event.

#### Scenario: Home group set before joining
- **WHEN** Ben, home group "platform", accepts an invite to "design"
- **THEN** he is an ask-only member of "design", his home group stays "platform", and his routes never answer 403

#### Scenario: User in no group
- **WHEN** a user without a home group accepts an invite to "design"
- **THEN** "design" becomes their home group

#### Scenario: Broken membership blocks accepting
- **WHEN** a suspended user tries to accept an invite
- **THEN** the accept is refused with "Your access is suspended" and no membership changes

### Requirement: Group admin removes ask-only members and withdraws invites
A group admin SHALL be able to remove an ask-only member from their group and withdraw a pending invite. Removing an
ask-only member SHALL end only the gifts and asks between that user and the group's members (share-requests "Group
change ends sharing ties"). A group admin MUST NOT remove a member whose home group is their group.

#### Scenario: Ask-only member removed
- **WHEN** Kenji removes Ana (home "platform") from "design"
- **THEN** Ana is no longer in "design", her gifts and asks with "design" members end, and her "platform" state is unchanged

#### Scenario: Home member cannot be removed
- **WHEN** Kenji tries to remove Priya, whose home group is "design"
- **THEN** the server answers 403 and the web client shows "Only an admin can remove a home member"

### Requirement: Group admin cannot change home groups
A group admin MUST NOT set, change or clear any user's home group, and MUST NOT add a user to any group except by an
accepted invite or invite link.

#### Scenario: Home group change refused
- **WHEN** a client of group admin Kenji submits a home group change for Ana
- **THEN** the server answers 403 and Ana's memberships are unchanged

### Requirement: Group admin sets the group's spare order
A group admin SHALL set their group's spare order in two parts: "Try first" (people whose shared accounts go first, in
the admin's order) and "Sort the accounts by" ("Expiring tokens first", the default; "Most room left first"; or
"Custom", the sort-key builder), using only the group's allowed sort keys. Saving SHALL apply to the next routing
decision; "Reset to default" SHALL restore the default with nobody tried first.

#### Scenario: Person tried first
- **WHEN** Ana adds Ben to "Try first" in "platform" and saves
- **THEN** Ben's shared accounts that may serve a request rank before everyone else's, and the rest are sorted by the chosen strategy

#### Scenario: Person tried first who cannot answer
- **WHEN** Ben is tried first but his only account is at its limit for others
- **THEN** the preview answers with the next account and says "Tried first but skipped: Ben's Claude Max 20x" with the reason

#### Scenario: Order saved
- **WHEN** Ana sets "platform"'s order to `planType` rank (unlimited, subscription_window, metered), then `reset` earliest first, and saves
- **THEN** the next new conversation reaching the spare tokens uses that order

#### Scenario: Key not allowed
- **WHEN** a client submits an order with people tried first (`owner`) and the realm admin did not allow `owner` for "platform"
- **THEN** the server rejects it and the stored order is unchanged

### Requirement: Spare order preview shows people tried first
The spare order editor SHALL show, for each person tried first, the accounts they share, and its live preview SHALL
name each person tried first who was skipped, with the reason.

#### Scenario: Person shares nothing
- **WHEN** Ana adds Mei, who shares no account, to "Try first"
- **THEN** Mei's row says "Shares no account, so this changes nothing"


### Requirement: Group admin sets the default limit within bounds
A group admin SHALL be able to set their group's `defaultLimit` within the group's bounds (litellm-admin "Sharing rules
validation"). Every other sharing rule SHALL be shown to the group admin as read-only, under one note "You set the default
limit. Your realm admin sets the bounds below." (not a label repeated on every bound).

#### Scenario: Default limit changed
- **WHEN** Ana sets "platform"'s default limit to 50% and its highest limit is 70%
- **THEN** new accounts in "platform" start with limit 50%

#### Scenario: Bound shown locked
- **WHEN** Ana opens the group settings
- **THEN** highest limit, biggest gift, provider limits, leftover margin, ask expiry and allowed sort keys are shown read-only under the note "Your realm admin sets the bounds below" and cannot be edited

### Requirement: Group audit reads in words
The group admin's Audit page SHALL describe each change in words a member uses: invite links by who made them and when
(never the link id), spare orders by their strategy names ("Expiring tokens first"), never sort-key ids.

#### Scenario: Join through a link
- **WHEN** Lea joins "platform" through Ana's invite link made Mon 09:12
- **THEN** the audit row reads "Joined through invite link · Ana Kovacs's link of Mon 09:12"

#### Scenario: Spare order change
- **WHEN** Ana switches "platform" from most room left to expiring tokens first
- **THEN** the audit row shows "Most room left first" struck through and "Expiring tokens first"

### Requirement: Spare order preview
The group settings SHALL show, for a chosen member and model, which account the member's next new conversation would
use from the spare tokens under the order being edited, and the ranked list of allowed accounts with each sort key's
value.

#### Scenario: Preview follows the edit
- **WHEN** Ana moves `reset` above `headroom` in the editor without saving
- **THEN** the preview for Bob on `anthropic/claude-sonnet-4-5` re-ranks to put Derek's account (resets in 6 hours) above Johnny's (resets in 2 days)

### Requirement: Group admin reads the group's sharing state
A group admin SHALL see their group's accounts (name, owner, provider, plan, status, limit, each window's use and
reset), active gifts and open asks involving their members, read-only. They SHALL NOT see credentials, provider
emails, or request content.

#### Scenario: Gifts listed
- **WHEN** Ben gives Priya 20% of "Claude Max 20x" and Ana opens "My group"
- **THEN** she sees "Ben → Priya · 20% every week" with the used part, and no button to change or stop it

### Requirement: Group admin reads the group's audit log
A group admin SHALL see audit events whose subject is their group, its members or its accounts, filtered by actor,
action and time, read-only.

#### Scenario: Own group only
- **WHEN** Ana opens the audit tab
- **THEN** she sees "platform" events (gifts, invites, rule changes, account pauses) and no events of other groups

### Requirement: Group admin actions are audited
Every group-admin write SHALL be written to `audit_events` with the group admin as actor, the group, before, after and
source "web (group admin)".

#### Scenario: Invite audited
- **WHEN** Kenji invites Ana and Ana accepts
- **THEN** `audit_events` holds the invite by Kenji and the acceptance by Ana, each with before and after membership

### Requirement: Group admin creates invite links
A group admin SHALL be able to create invite links for their home group, and a realm admin for any group, each with a
lifetime of 1 hour, 1 day, 7 days, 14 days or 30 days, never above the realm maximum (admin-plugin "Invite link
maximum"), and a number of uses (1, 5, 10, 25, 50 or no limit). Realm admins and group admins SHALL be offered the same
options. A group SHALL have at most
20 live links. The link SHALL be shown once, built from the configured web base URL as `<web-base>/join/<token>`.

#### Scenario: Link created
- **WHEN** group admin Kenji creates a link for "design" with 7 days and 10 uses
- **THEN** he sees `https://<domain>/join/<token>` once with "Copy", and the links list shows "Expires in 7 days, 0 of 10 used"

#### Scenario: Lifetime above the realm maximum
- **WHEN** the realm maximum is 7 days and Kenji asks for 30 days through the API
- **THEN** the server answers 422 and no link is created

#### Scenario: Link for another group
- **WHEN** group admin Ana of "platform" creates, lists or revokes a link naming "design"
- **THEN** the server answers 403 and nothing in "design" changes

#### Scenario: Forged host
- **WHEN** Kenji creates a link with the request header `Host: evil.example`
- **THEN** the link still starts with the configured web base URL

### Requirement: Invite links grant plain membership only
An invite link SHALL only add the person as a member: as home group when they have no group, otherwise as an ask-only
member, following "Accepting an invite never leaves a user without a home group". A link SHALL NOT carry or grant any
role.

#### Scenario: Existing user from another group
- **WHEN** Ana (home "platform") joins "design" through a link
- **THEN** she is an ask-only member of "design" and her home group stays "platform"

#### Scenario: Role cannot be smuggled
- **WHEN** a link create request includes `"role": "group-admin"`
- **THEN** the field is rejected with 422 and no link is created

### Requirement: Joining through an invite link
Opening a link SHALL show the group name and "Join". A signed-in user SHALL join with one click. A person without an
account SHALL create one on Keycloak's sign-up page and come back to the join page.

#### Scenario: Signed-in user joins
- **WHEN** a signed-in user opens a valid link and clicks "Join design"
- **THEN** they are a member of "design" and the web client opens on "design"

#### Scenario: New person joins
- **WHEN** Lea, who has no account, opens a valid link and selects "Create an account"
- **THEN** Keycloak's sign-up page opens, and after she verifies her email she is back on the join page and joins "design" with one click

#### Scenario: Link opened while signed out
- **WHEN** an existing user opens a valid link while signed out and clicks "Sign in to join"
- **THEN** after Keycloak's sign-in they are back on the join page with "Join design", and no return URL from the request was used

### Requirement: Invite link use is atomic and checked
Accepting SHALL check, in one database statement in the membership transaction, that the link is not revoked, not
expired and under its use limit, and count one use. A person who is already a member SHALL NOT use a slot. Every
invalid link state SHALL answer the same "This invite link is invalid or has expired".

#### Scenario: Last slot taken twice
- **WHEN** two people accept a link with 1 use left at the same moment
- **THEN** exactly one joins and the other sees "This invite link is invalid or has expired"

#### Scenario: Already a member
- **WHEN** a member of "design" opens a "design" link and clicks "Join"
- **THEN** they see "You are already in design" and the link's use count is unchanged

#### Scenario: Revoked link
- **WHEN** Kenji revokes a link and someone opens it a second later
- **THEN** they see "This invite link is invalid or has expired" and nobody joins

### Requirement: Invite link tokens are secrets
Tokens SHALL have at least 128 bits from a CSPRNG and SHALL be stored only as a SHA-256 hash. Tokens SHALL NOT appear in
logs (keyconnect-api and the edge access logs of every shipped edge, which mask the path segment after `/join/` and
`/api/web/invite-links/`), audit rows or error text; the audit SHALL name the link id. The join page SHALL remove the token from the address
bar after loading and send no Referer.

#### Scenario: Token not stored
- **WHEN** an operator reads the `invite_links` table
- **THEN** it holds the token hash and no token

#### Scenario: Token not logged
- **WHEN** a person joins through a link
- **THEN** the access log, application log and audit row contain the link id and no token

### Requirement: Group admin manages invite links
A group admin SHALL see their group's links with creator, expiry, uses and status, and revoke any of them; a realm
admin SHALL see and revoke links of every group. Creating, revoking and every join SHALL be audited with the link id.
Expired links SHALL be deleted 30 days after expiry.

#### Scenario: Leaked link revoked
- **WHEN** Kenji sees a link posted in a public chat and clicks "Revoke"
- **THEN** the link stops working at once and the audit shows the revoke by Kenji

### Requirement: Group accounts page for group admins
The web client's "My group" SHALL list the group's group accounts with status, limit, "Managed by" and the actions
Connect, Sign in again, Rename, Pause and Disconnect (subscription-accounts "Group accounts managed by admins"). Each
change SHALL save on its own and be audited with source "web (group admin)".

#### Scenario: Re-login from My group
- **WHEN** "Team Claude" needs a new sign-in and Ana opens My group
- **THEN** its row shows "Sign in again" first, and the group's other accounts keep routing meanwhile

### Requirement: Group account browser routes
Group accounts SHALL be managed from the web client through `/api/web/group/accounts` (list, connect an API key),
`/api/web/group/accounts/{id}` (rename, limit, pause, disconnect), `/api/web/group/accounts/{id}/relogin` and
`/api/web/group/logins` (start a login, read it, post the pasted address) and `/api/web/group/providers` (what the
Connect dialog offers), each after the group admin scope check of "Group admin role scoped to the home group".

#### Scenario: Group account of another group
- **WHEN** group admin Ana calls `PATCH /api/web/group/accounts/{id}` for a group account of "data"
- **THEN** the response is 403 and the account is unchanged

### Requirement: Group account sign-in safeguards
A new subscription login for a group account SHALL be refused (400) unless the provider-terms warning was confirmed,
and the group login routes SHALL pass a provider's sign-in address to the page only when it is `https://`.

#### Scenario: Terms not confirmed
- **WHEN** a client starts a "Claude Max" group login without confirming the provider-terms warning
- **THEN** the response is 400 and no login starts

#### Scenario: Sign-in address that is not https
- **WHEN** a provider answers a device-code start with a `javascript:` verification address
- **THEN** the page gets no address and shows "The provider sent no safe sign-in page" instead of a link
