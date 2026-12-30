# admin-plugin Specification

## Purpose
Give realm admins KeyConnect's own views and controls inside the unchanged LiteLLM admin site, through LiteLLM's UI
plugin mechanism: groups and their sharing rules, people and roles, keys, accounts and providers, moved or refused
requests, health and the audit log.

## Requirements

### Requirement: Six pages in one short menu
The plugin's menu SHALL be one list without section headings: Groups, People, Accounts, Models, Health, Audit log, and the link
Usage. API keys SHALL be on People and moved or refused requests on Health. The old addresses `#keys` and `#requests` SHALL open
the page that holds them.

#### Scenario: Revoke a leaked key
- **WHEN** a realm admin opens People and selects Revoke on Bob's key under "API keys"
- **THEN** the confirmation names the key and Bob, and after it the key stops working

### Requirement: KeyConnect plugin registered in the LiteLLM admin site
The LiteLLM configuration SHALL register one UI plugin named `keyconnect` with display name "KeyConnect" and URL
`https://<LiteLLM admin host>/kc-plugin`, without a plugin key, through LiteLLM's plugin setting and with no change to
LiteLLM's code or image. keyconnect-api SHALL serve the plugin UI and its manifest there, with the pages listed
in "Plugin layout inside the LiteLLM frame".

#### Scenario: Plugin in the switcher
- **WHEN** a seated realm admin opens the LiteLLM admin site
- **THEN** the workspace switcher offers "KeyConnect", and choosing it shows the plugin in place of the AI Gateway view

#### Scenario: LiteLLM bump keeps the plugin
- **WHEN** a LiteLLM update pull request runs the conformance suite
- **THEN** a test checks that LiteLLM lists the `keyconnect` plugin, issues a claim for it, and that the claim decrypts with KeyConnect's derived key, and the update fails if not

#### Scenario: Existing install keeps its stored LiteLLM credentials
- **WHEN** an install from before the plugin is upgraded and LiteLLM gets `LITELLM_SALT_KEY` for the first time
- **THEN** the salt key is set to the value of `LITELLM_MASTER_KEY` (LiteLLM's former encryption key), so LiteLLM still reads its stored deployments, and keyconnect-api receives only the derived key

#### Scenario: Upgrade with a .env that lacks the salt key
- **WHEN** an operator runs `deploy.sh plan` or `upgrade` on an existing install whose `.env` has no `LITELLM_SALT_KEY`
- **THEN** it stops before changing anything and says to set `LITELLM_SALT_KEY` to the value of `LITELLM_MASTER_KEY` and why (LiteLLM encrypted its stored credentials with the master key), without printing the key, and that only a new install sets a random value

### Requirement: Admin site opens in KeyConnect the first time
The LiteLLM admin host's root `/` SHALL open LiteLLM in the KeyConnect workspace when the browser has no saved
workspace choice, and SHALL keep LiteLLM's saved choice otherwise. AI Gateway SHALL stay available in the switcher.
This SHALL use LiteLLM's own settings (`ROOT_REDIRECT_URL` to keyconnect-api's start page `/kc-plugin/start`,
`DOCS_URL=/docs`) and no change to LiteLLM's code, image or the edge.

#### Scenario: First visit
- **WHEN** a seated admin opens `https://<LiteLLM admin host>/` in a browser that never chose a workspace
- **THEN** LiteLLM opens with KeyConnect selected and the plugin shown

#### Scenario: Admin chose AI Gateway before
- **WHEN** an admin who last chose AI Gateway in the switcher opens the admin host's root again
- **THEN** LiteLLM opens in AI Gateway

#### Scenario: LiteLLM renames its workspace setting
- **WHEN** a LiteLLM update pull request runs the conformance suite and LiteLLM no longer reads the workspace choice from `localStorage["litellm_plugin_mode"]`
- **THEN** the first-visit test fails and the update is not merged

### Requirement: Plugin layout inside the LiteLLM frame
The plugin SHALL draw no top bar of its own; LiteLLM's top bar holds the workspace switcher, account and theme. It
SHALL draw a sidebar with three sections, Setup (Groups, Models, Accounts), People and access (People,
Keys) and Operations (Requests, Health, Audit log), a Usage link that opens the web client's metrics, and the
signed-in admin at its foot. The sidebar, the page and every dialog or drawer SHALL end where the frame stops being
visible.

#### Scenario: Pages grouped by purpose
- **WHEN** a realm admin opens the KeyConnect workspace
- **THEN** the sidebar lists Groups, Models and Accounts under Setup; People and Keys under People and
  access; Requests, Health and Audit log under Operations; then Usage; and no second brand bar or theme toggle is drawn

#### Scenario: Long page under a LiteLLM banner
- **WHEN** LiteLLM shows a banner above the plugin frame and a page is longer than the window
- **THEN** the page scrolls to its last control, and the control is visible

#### Scenario: Drawer actions visible
- **WHEN** a realm admin opens a person's drawer in a frame taller than the visible window
- **THEN** the drawer's action buttons are visible without scrolling the LiteLLM page

### Requirement: Plugin requests are authenticated by gate, claim and membership
Every plugin API request SHALL pass the LiteLLM admin host's gate and carry a plugin session from
`/kc-plugin/api/plugin-auth`. That route SHALL accept LiteLLM's identity claim only if it decrypts with the derived key
for `keyconnect`, names plugin `keyconnect`, is unexpired, and names the gate session's user. The role SHALL come from
KeyConnect's records (`keyconnect-admin`, membership); the claim's role SHALL NOT be trusted.

#### Scenario: Expired claim
- **WHEN** a plugin request carries a claim whose expiry passed
- **THEN** it is refused with 401 and the page asks LiteLLM for a new claim

#### Scenario: Claim for another plugin
- **WHEN** a claim names plugin `reports`
- **THEN** the request is refused with 401

#### Scenario: Role removed
- **WHEN** an admin loses `keyconnect-admin` in the plugin while another admin's plugin is open
- **THEN** that admin's next plugin request answers 403

#### Scenario: Claim for another user
- **WHEN** admin Ben's gate session posts a valid claim naming admin Ana
- **THEN** the exchange is refused with 401 and no plugin session is issued

#### Scenario: No plugin session
- **WHEN** a request with a valid gate session but no plugin session calls a plugin page API
- **THEN** it is refused with 401

#### Scenario: Claim accepted
- **WHEN** LiteLLM posts a fresh claim for seated admin Ben to the plugin frame and the frame exchanges it
- **THEN** the plugin shows "Signed in through LiteLLM as Ben" and its page APIs answer for Ben

### Requirement: Several tabs of one admin
The plugin's CSRF token SHALL belong to the gate session, so every tab of the same sign-in can save.

#### Scenario: Two tabs
- **WHEN** an admin opens the admin site in a second tab and then saves in the first
- **THEN** the save works; a token of another sign-in is refused with 403

### Requirement: Groups page
The Groups page SHALL show one group at a time, chosen from a one-row tab strip of the groups with a "+" tab ("New
group") at its end, and let a realm admin create, rename and delete groups (membership). Under it SHALL be three cards:
"Members", "Sharing limits" and "Invite links". "Sharing limits" SHALL show only "Share of one account" and "One gift"; the
other rules SHALL be under "More rules", closed at first, and open by itself when one of them blocks saving.

#### Scenario: No inner scroll bars
- **WHEN** a realm admin opens Groups
- **THEN** neither the tab strip nor a card scrolls vertically by itself, and header actions align with the card edge

#### Scenario: Rare rules are folded
- **WHEN** a realm admin opens "platform"
- **THEN** two limits are shown, and Claude accounts, leftovers, asks, use before own accounts and sorting appear after "More rules"

#### Scenario: Save bar
- **WHEN** an admin changes a limit
- **THEN** a save bar appears, and saving applies the same validation as litellm-admin "Sharing rules validation"

#### Scenario: Two admins change one group
- **WHEN** Ben saves limits that another admin changed meanwhile
- **THEN** the save bar says "Changed by someone else, reload" and offers "Reload" instead of "Discard"; it shows the other's values and the next save works

#### Scenario: Invite links listed
- **WHEN** an admin opens "design"
- **THEN** the group's invite links are listed with creator, expiry, uses and "Revoke" (group-administration)

#### Scenario: Picking a group from the tabs
- **WHEN** a realm admin opens Groups with "platform", "design" and "data"
- **THEN** one row of tabs shows the three groups and "+", and choosing "design" shows that group's settings
- **AND** the tab strip shows no vertical scroll bar

#### Scenario: Group created
- **WHEN** a realm admin selects the "+" tab ("New group"), enters "research" and saves
- **THEN** "research" appears as a tab with 0 members and is chosen

#### Scenario: Duplicate group name
- **WHEN** a realm admin creates a group named "data" while "data" exists
- **THEN** the dialog says "A group named data already exists." and nothing is created

#### Scenario: Group deleted
- **WHEN** a realm admin deletes "research" with 2 members and 1 account
- **THEN** a confirmation names the 2 members and 1 account first, and after confirming identity "Deleting a group shuts its tenant down" applies

#### Scenario: Invalid value refused
- **WHEN** an admin sets highest share 73 for "platform"
- **THEN** the page refuses it with "Use a multiple of 5 between 10 and 100" and nothing is written

### Requirement: Group accounts on Accounts
The Accounts page SHALL show every group account (no owner, one group, connected by a group admin) as
"Group account · <group> · managed by <name>", and SHALL show "Shared with all groups" only for a provider shared with
all groups. A realm admin SHALL be able to pause, resume and disconnect a group account there, after confirming.
Connecting a group account SHALL stay the group admin's job in the web client: the page SHALL offer no "add group
account" action.

#### Scenario: Group account named by its group
- **WHEN** a realm admin opens Accounts while "design" has a group account "Design team Claude" that Kenji connected, and a DeepSeek key is shared with all groups
- **THEN** the Claude group lists "Design team Claude" as "Group account · design · managed by Kenji Mori", only the DeepSeek key says "Shared with all groups", and the page offers no action to add a group account

#### Scenario: Realm admin disconnects a group account
- **WHEN** a realm admin opens "Design team Claude", chooses Disconnect and confirms
- **THEN** design's spare tokens stop using it at once, its credentials are deleted, and the audit log records the disconnect with source "LiteLLM plugin"

### Requirement: Spare tokens movable switch
"More rules" on the Groups page SHALL include "Members may use shared tokens before their own" (on by
default), saved with the other limits. Turning it off SHALL say in the confirmation that every member's spare tokens go
back to the end of their queue.

#### Scenario: Turn off
- **WHEN** a realm admin turns the switch off for "platform" and saves
- **THEN** the confirmation names the effect, the rule is stored, and every "platform" member's queue ends with the spare tokens

### Requirement: Realm admin does not edit the order
The Groups page SHALL show the group's current order as one sentence and offer "Reset the group's order to the
default", and SHALL NOT edit the order itself; the group admin sets it in the web client.

#### Scenario: Order belongs to the group admin
- **WHEN** a realm admin opens Groups for "platform"
- **THEN** "More rules" shows "Now: Expiring tokens first" and the allowed sorting, and no order editor

#### Scenario: Option in use cannot be removed
- **WHEN** the group's order uses "Try first" and the realm admin unticks it
- **THEN** saving is blocked with "The group's current order uses Try first. Keep it allowed, or reset the order to the default."

### Requirement: Clamp preview before saving lower bounds
Before saving a lower bound, the Groups page SHALL list every stored owner limit and gift the next sync would clamp,
and SHALL save only after "Save and clamp".

#### Scenario: Lower highest share
- **WHEN** an admin lowers "platform" highest share from 80% to 60% while Johnny's Claude Max is shared up to 70%
- **THEN** the dialog lists "Johnny Reyes's Claude Max limit 70% to 60%" before saving

### Requirement: Appoint group admins from the plugin
"Members" on the Groups page SHALL be a table that sorts and filters by name and role. Each home member's row SHALL have a role choice, "Member" or "Group admin", that grants or removes the
`keyconnect-group-admin` role at once. Realm admins and people from other groups ("Guest") SHALL have no choice. Both SHALL be
audited.

#### Scenario: Group admin appointed
- **WHEN** a realm admin sets Ana's role in "platform" to "Group admin"
- **THEN** Ana gets the role, an audit row "Group admin appointed" is written, and Ana sees "My group" in the web client

#### Scenario: Not a home member
- **WHEN** a client of a realm admin asks the API to make Kenji, ask-only in "platform", its group admin
- **THEN** the plugin refuses with "Kenji's home group is design"

### Requirement: Models page
The Models page SHALL list the models people can call in one collapsible section per model maker (Anthropic, OpenAI,
Google, ...); each header SHALL name the maker, its model count, the groups that can use its models (a group can use a
model when one of its active accounts serves it) and its routes. A row SHALL show the model id, short names, context,
max output, price per 1M tokens and groups. A short name SHALL point to a model of the same provider.

#### Scenario: Short name added
- **WHEN** an admin adds short name "opus" pointing to `anthropic/claude-opus-4-1`
- **THEN** requests for "opus" route to that model and an audit row is written

#### Scenario: Short name across providers refused
- **WHEN** an admin changes short name "claude" to point to `openai/gpt-5`
- **THEN** the page refuses it with "A short name can't switch provider."

#### Scenario: Grouped by provider
- **WHEN** a realm admin opens Models with 20 Anthropic and 34 OpenAI models served
- **THEN** the page shows an Anthropic and an OpenAI section, each header with its model count, the groups that can use
  its models and its routes, and no model row outside a section

### Requirement: Models page holds hundreds of models
The Models page SHALL offer Search (model id or short name), a Provider and a Group filter and a "Showing N of M"
count. When more than 30 models are listed every section SHALL start collapsed; a search or filter SHALL open the
sections with matches and hide the others. A dated snapshot (`<id>-YYYYMMDD` or `<id>-YYYY-MM-DD` while `<id>` is listed)
SHALL fold under its alias as "N dated versions". The page SHALL NOT page or load more on scroll.

#### Scenario: Many models collapsed
- **WHEN** a realm admin opens Models with 120 models from 6 providers
- **THEN** 6 collapsed sections show, each with its count, and "Expand all" opens every section

#### Scenario: Search finds a model
- **WHEN** the admin types "haiku"
- **THEN** only the Anthropic section shows, open, listing `claude-haiku-4-5` and `claude-3-5-haiku`, each with "1 dated
  version", and the count reads "Showing 4 of 120 models"

#### Scenario: Dated versions folded
- **WHEN** `anthropic/claude-haiku-4-5` and `anthropic/claude-haiku-4-5-20251001` are both served
- **THEN** one row shows `claude-haiku-4-5` with "1 dated version", and opening it lists `claude-haiku-4-5-20251001`

### Requirement: Short names and prices above the model list
The Models page SHALL show "Add short name" as its primary header action (a dialog with Short name and Points to), a
"Models (N)" / "Short names (N)" tab pair above the list, and the price and limit data's source, last update and model
count as one status line under the title. A short name SHALL also show on its model's row and in its drawer, which
offers "Add short name" with the model chosen. These entry points SHALL sit above the fold at 1440x900 and 375x812 with
120 models listed.

#### Scenario: Entry points with many models
- **WHEN** a realm admin opens Models with 120 models at 375x812
- **THEN** "Add short name", the "Short names" tab and the prices status line are visible without scrolling

#### Scenario: Short name from the model drawer
- **WHEN** the admin opens `anthropic/claude-opus-4-1` and selects "Add short name" in its drawer
- **THEN** the dialog opens with Points to set to `anthropic/claude-opus-4-1`, and after Add the model's row shows the
  new short name

### Requirement: Model drawer shows LiteLLM's model data
Selecting a model row SHALL open a drawer with its short names, context, max output, input, output and cache read
price per 1M tokens, what it can do (vision, tools, reasoning, prompt caching, PDF input, each as Yes or No in text),
its dated versions, the routes that serve it with their account count, groups and endpoint host, and its connection
settings. The drawer SHALL show no key, owner email or internal id.

#### Scenario: Model details
- **WHEN** a realm admin opens `anthropic/claude-sonnet-4-5`
- **THEN** the drawer shows "200,000 tokens" context, "64,000 tokens" max output, "$3.00 in, $15.00 out, $0.30 cache
  read per 1M tokens", Reasoning "Yes", and the routes Claude subscription and GitHub Copilot with their accounts

### Requirement: Connection settings per model and per route
A realm admin SHALL be able to set a whole-answer timeout (30 to 600 s) and a first-byte timeout (10 to 600 s, at most
the whole-answer one) for a model (its dated versions inherit) or for a route (a provider such as "Anthropic API"), and
up to 10 extra headers on an API-key route. A model's value SHALL win over its route's, a route's over the gateway
default; the drawer SHALL show each value's origin. Changes SHALL be audited with source "LiteLLM plugin".

#### Scenario: Slow reasoning model
- **WHEN** a realm admin sets the first-byte timeout of `openai/o3-pro` to 300 s
- **THEN** the drawer shows "300 s, this model", the next `o3-pro` request waits up to 300 s for its first byte, and an
  audit row "Model settings changed" is written

#### Scenario: Header on a subscription route refused
- **WHEN** a realm admin opens the Claude subscription route's settings
- **THEN** there is no header field, with "Subscription sign-ins send only what the provider's own app sends."

#### Scenario: Out-of-range timeout refused
- **WHEN** a realm admin enters a first-byte timeout of 700 s, or one longer than the whole-answer timeout
- **THEN** the field says why ("At most 600 s." or "At most the whole-answer timeout.") and Save stays disabled

#### Scenario: What KeyConnect sets is shown, not editable
- **WHEN** a realm admin opens a model's connection settings
- **THEN** "Set by KeyConnect" lists keys and endpoint, retries, message and thinking handling, rate limits and order,
  and prices, each with one sentence why, and none of them has a control

### Requirement: A timeout save never overwrites another admin's
Saving or clearing the settings of a model or a route SHALL name the settings it was based on (`was`) and SHALL be refused with 409
when they changed meanwhile.

#### Scenario: Two admins change the same timeout
- **WHEN** Ben saves 90 s for a model after another admin saved 400 s, with the drawer still open from before
- **THEN** the drawer says "Changed by someone else, reload", 400 s stays, and "Reload" shows it

### Requirement: Extra headers are write-only and checked
Extra header values SHALL be stored encrypted and never returned by the plugin API or shown; the drawer shows the name,
"Set, hidden", Replace and Remove, and audit rows hold names only. A name SHALL be refused when it carries credentials, is a
transport header or is set by KeyConnect or LiteLLM. A name SHALL be a header token up to 64 characters, a value 1 to
1024 visible characters without line breaks.

#### Scenario: Egress token kept secret
- **WHEN** a realm admin adds header `X-Egress-Token` with a value to the DeepSeek route and reopens the drawer
- **THEN** the drawer shows `X-Egress-Token` "Set, hidden" with Replace and Remove, the page and the API answer hold no
  value, and the audit row lists the name only

#### Scenario: Credential header refused
- **WHEN** a realm admin adds header `authorization` to the OpenAI API route
- **THEN** the dialog says "KeyConnect sets the key. This header can't be added." and nothing is saved

#### Scenario: Header KeyConnect sets refused
- **WHEN** a realm admin adds `Anthropic-Beta`, `User-Agent`, `X-LiteLLM-Tags` or `Content-Type` to the Anthropic API
  route
- **THEN** each is refused with "KeyConnect or LiteLLM sets this header." and nothing is saved

### Requirement: People page
The People page SHALL list every KeyConnect member with name, email, home group, groups they can ask in, role, status,
and key and account counts, searchable by name, email or group. It SHALL list a realm admin without a group too, and
SHALL NOT list other signed-up people without a group.

#### Scenario: Someone without a group
- **WHEN** a person signed up but was never placed in a group
- **THEN** the People page does not list them

### Requirement: Person drawer
Opening a person SHALL show a drawer with their keys, accounts and gifts and the actions "Revoke all keys", "Pause all
accounts" and, for anyone but a realm admin, "Set a temporary password" and "Remove passkeys" (the API says who: `can_reset_sign_in`). After the first sign-in, names, emails and passwords SHALL be the person's own.

#### Scenario: Stolen laptop
- **WHEN** an admin opens Bob and selects "Revoke all keys"
- **THEN** every key of Bob's stops working on every server, Bob is notified, and one audit row is written

#### Scenario: Lost temporary password
- **WHEN** a realm admin opens Bob and selects "Set a temporary password"
- **THEN** the drawer shows a new temporary password once, in place, Bob's old password stops working, and he must choose his own at the next sign-in

#### Scenario: Lost device
- **WHEN** a realm admin opens Bob, selects "Remove passkeys" and confirms, with a sign-in from the last 15 minutes
- **THEN** every passkey and authenticator app of Bob's is deleted in Keycloak, his browser and desktop sessions end, one audit row "Passkeys removed" is written, and he signs in with his password

#### Scenario: Passkeys of a realm admin
- **WHEN** a client asks the API to remove another realm admin's passkeys
- **THEN** it answers 403 and removes nothing; the operator does it on the server

### Requirement: Add people from the plugin
"Add people" on the People page SHALL add one person (name, email, home group, optionally group admin) with a temporary
password shown once, or create an invite link for a chosen group (expiry, number of uses) shown once.

#### Scenario: Add one person with a temporary password
- **WHEN** a realm admin selects "Add people", keeps "One person", enters "Nina Berg", nina.berg@northwind.dev and home group "design", and selects "Add person"
- **THEN** Nina exists with that home group, the dialog shows a temporary password once, Nina must choose her own password at the first sign-in, and one audit row "Person added" is written

#### Scenario: Email already in KeyConnect
- **WHEN** a realm admin adds a person with an email someone in KeyConnect already uses
- **THEN** the dialog says "Someone with this email is already in KeyConnect." and nothing is created

#### Scenario: Invite link from People
- **WHEN** a realm admin selects "Add people", picks "Invite link", group "data", "50 people" and selects "Create link"
- **THEN** the link is shown once and anyone with it can make an account and join "data" until it expires or 50 people used it

### Requirement: Invite link maximum
The plugin's Groups page SHALL let a realm admin set the longest lifetime of an invite link for the whole realm (1, 7,
14 or 30 days; default 7). It SHALL save at once when changed, be audited, apply to links created afterwards, and leave
live links unchanged.

#### Scenario: Maximum lowered
- **WHEN** a realm admin sets the invite link maximum to 1 day
- **THEN** the next "Expires after" choice for any admin offers only "1 hour" and "1 day", and links created earlier keep their expiry

### Requirement: Temporary passwords are guarded
A realm admin SHALL set a temporary password only for a person who is not a realm admin, only when the email has no
Keycloak account yet ("Add people") or belongs to that KeyConnect person ("Set a temporary password"), and only with a
gate sign-in younger than 15 minutes. The person SHALL get an email "An admin set a new password for your KeyConnect
account" when mail is configured, and the action SHALL be audited.

#### Scenario: Another realm admin
- **WHEN** realm admin Ben selects "Set a temporary password" for realm admin Ana
- **THEN** the plugin refuses with "Admins get a new password from the server's operator." and nothing changes

#### Scenario: Email already has an account
- **WHEN** a realm admin adds a person whose email already has a Keycloak account but no KeyConnect membership
- **THEN** the dialog says "This person already has an account. Send them an invite link instead." and no password is set

#### Scenario: Old admin session
- **WHEN** a realm admin whose gate sign-in is 2 hours old selects "Set a temporary password"
- **THEN** Keycloak asks for the sign-in again before the password is set

### Requirement: First run creates the first group
When no group exists, the plugin's Groups page SHALL show only "Welcome to KeyConnect" with a group name and "Create
group". Creating it SHALL make it the realm admin's home group and open People with "Add people" focused. When groups
exist (a settings file) but nobody has a home group, it SHALL show the same page with "Your group" and "Join group".

#### Scenario: Server set up from a settings file
- **WHEN** the first realm admin opens the plugin, groups "design" and "platform" exist and nobody is in one, and they choose "platform"
- **THEN** their home group is "platform", and People opens with them listed and "Add people" focused

#### Scenario: Fresh install
- **WHEN** the first realm admin opens the plugin on a fresh install and creates the group "team"
- **THEN** "team" exists, the admin's home group is "team", and People opens with "Add people" focused, without a notification

### Requirement: People drawer manages membership and roles
The person drawer SHALL let a realm admin set or change the home group, add any number of ask-only groups (each other group, one "+" at a time) and remove them, grant and remove
the admin and group-admin roles, and suspend or restore the person (membership). Changes that end gifts, move keys or
accounts, or block access SHALL be confirmed with what they do.

#### Scenario: Move confirmed
- **WHEN** a realm admin changes Ana's home group from "platform" to "data"
- **THEN** a confirmation lists "Her 2 gifts end, her keys and her Claude Max move to data" before anything changes

#### Scenario: Leaver
- **WHEN** a realm admin suspends Bob and confirms
- **THEN** Bob's keys stop within 60 seconds, his accounts pause, he is signed out, and the drawer shows "Suspended" with "Restore"

### Requirement: Roles and ask-only groups as tag rows
The person drawer SHALL show "Can also ask in" and "Roles" as the same tag row: one tag per value with a remove button
named "Remove <value>", and a "+" button ("Add group", "Add role") opening a menu of the values still available,
usable by keyboard (arrow keys, Escape closes the menu first) with 44 px targets on phones. A realm admin SHALL hold and
show only "Realm admin"; "Group admin of <home group>" needs a home group. The last realm admin SHALL stay.

#### Scenario: Realm admin covers group admin
- **WHEN** a realm admin opens Ana (group admin of platform), selects "Add role" and picks "Realm admin"
- **THEN** Roles shows one tag "Realm admin" with "Remove Realm admin", "Group admin of platform" is neither shown nor
  offered, and an audit row "Role granted" is written

#### Scenario: Realm admin removed
- **WHEN** the admin then selects "Remove Realm admin" while Ben is also a realm admin
- **THEN** Roles shows "Member", and "Add role" offers "Realm admin" and "Group admin of platform"

#### Scenario: Last realm admin kept
- **WHEN** a realm admin selects "Remove Realm admin" on Ben, the only realm admin
- **THEN** the drawer says "Appoint another realm admin first." and Ben keeps the role

### Requirement: Keys on the People page
"API keys" on the People page SHALL list every API key with owner, group, last use and status, searchable by person, key name or
group, and SHALL let a realm admin revoke a key after confirming. Revoking SHALL take the same path as a user's own
revoke and notify the owner.

#### Scenario: Leaked key
- **WHEN** an admin revokes Sofia's "laptop" key
- **THEN** the key stops working on every server and Sofia is notified

### Requirement: Accounts page
The Accounts page SHALL list every connected account grouped by provider, each provider with its account
count, state, error rate and slow-request time for the last hour, and each account with owner (a group account or a
shared provider: its own label), group, status, the limit that runs out first or, for pay-per-token accounts, the price per million tokens
and the spend this week. It SHALL show no credentials or provider emails.

#### Scenario: Grouped by provider
- **WHEN** a realm admin opens Accounts and expands Claude, ChatGPT and DeepSeek
- **THEN** each shows as a group with its accounts, a Claude Pro account showing "5-hour window 62% used" and a DeepSeek key showing "$0.27 / $1.10 per 1M tokens, $14 this week"

### Requirement: Shared provider picker
"Add shared provider" on Accounts SHALL first show a picker with a search field, "Sign in with an account"
(the subscription logins) and "Use an API key" (the most used, "Show all", and "Other (OpenAI-compatible)"). The list
SHALL come from the server's provider catalogue, never from a list in the plugin.

#### Scenario: Find one of many providers
- **WHEN** a realm admin types "open" in the picker
- **THEN** only the matching providers and "Other (OpenAI-compatible)" are shown, whatever number the server offers

#### Scenario: Provider that is not listed
- **WHEN** a realm admin searches for a provider the server does not know
- **THEN** the picker says that nothing matches and offers "Other (OpenAI-compatible)", which asks for the base URL and key

### Requirement: Add shared provider dialog
After a provider is chosen, the dialog SHALL ask for an optional Name (empty = "<Provider> (shared)", the rules and
messages of other account names) and "Each group may use" with the hint "An even split by default. Change it per group
later.". For a key it SHALL also ask for the fields that provider needs and a weekly budget; for a
sign-in it SHALL show the terms warning, then the provider's sign-in.

#### Scenario: Add a shared provider without a name
- **WHEN** a realm admin adds a DeepSeek key in "Add shared provider" and leaves Name empty
- **THEN** the list and the account's drawer show it as "DeepSeek (shared)"

#### Scenario: Duplicate shared provider name
- **WHEN** a realm admin adds a key named "company deepseek key" while "Company DeepSeek key" is shared
- **THEN** the dialog stays open with "You already have an account named 'Company DeepSeek key'." and nothing is added

### Requirement: Provider groups start collapsed
Each provider group on Accounts SHALL be collapsible and SHALL start collapsed, showing its name, summary
account count and pause action. A collapsed group SHALL show a badge for accounts that need attention ("1 needs attention") and for
signed-out ones ("1 signed out"). "Expand all" and "Collapse
all" SHALL open or close every group.

#### Scenario: Collapsed by default
- **WHEN** a realm admin opens Accounts while one Claude account is paused
- **THEN** every provider group is collapsed, Claude's row has the badge "1 needs attention", and Expand all opens every group

### Requirement: Pausing accounts and providers
A realm admin SHALL be able to pause and resume one account or a whole provider, after confirming. A paused account or
provider SHALL get no new requests; ongoing conversations on it SHALL move to other accounts and keep their thinking
signatures. The page SHALL list gifts below the accounts with "End gift", confirmed, notifying both people.

#### Scenario: Provider outage
- **WHEN** an admin pauses Claude during an Anthropic outage
- **THEN** no request goes to any Claude account, the owners see "Paused", and an audit row is written

#### Scenario: Pause one account
- **WHEN** an admin pauses Derek's Claude Pro
- **THEN** no request goes to it, Derek sees "Paused", and an audit row is written

#### Scenario: Gift given by mistake
- **WHEN** an admin ends Ben's gift to Priya and confirms
- **THEN** Priya can no longer use Ben's account through the gift and both are notified

### Requirement: Requests on the Health page
"Requests in the last 7 days" on the Health page SHALL list, for the last 7 days, every request that moved to another account or was refused, with
when, who, what happened and the retry time for refusals, with counts for moved, refused and lost (always 0), and
SHALL be searchable by person or group and filterable to moved or refused.

#### Scenario: Why was I refused
- **WHEN** an admin searches "Bob" after Bob reports a refusal
- **THEN** the page shows "Refused: every Claude account at its limit for others" with "Told to retry in 1h 40m"

### Requirement: Health page
The Health page SHALL be one list of checks: LiteLLM, keyconnect-api, Keycloak (sign-in), Postgres, Redis, the LiteLLM team mirror,
the last reconcile, running versions, router settings (read-only, from the server configuration) and edits refused on
LiteLLM's own pages. Each row SHALL show "Healthy" or "Issue" with a one-line reason, checks with an issue first and
expanded, and SHALL expand to its diagnostics. The page SHALL have no banners.

#### Scenario: All healthy
- **WHEN** every check passes
- **THEN** every row shows "Healthy", all rows are collapsed, and expanding Redis shows its latency and last success

#### Scenario: Redis down
- **WHEN** Redis stops answering
- **THEN** the Redis row is first, expanded, shows "Issue: not reachable since 10:42" with code `unreachable`, the last success and the correlation id

#### Scenario: Refused LiteLLM edit listed
- **WHEN** an admin saves a key change on LiteLLM's Virtual Keys page
- **THEN** the "Edits refused on LiteLLM's pages" row shows "Issue" and expands to the refused `POST /key/update` with the admin's name and the LiteLLM page

### Requirement: Health diagnostics are safe to show
Health diagnostics SHALL contain only a status code (`ok`, `unreachable`, `timeout`, `auth_failed`, `degraded`,
`drift`), latency, last success, last failure time and a correlation id. Raw error text, connection strings, hostnames,
addresses and secrets SHALL go only to the redacted server log.

#### Scenario: Database error with a password
- **WHEN** the Postgres check fails with an error text containing the connection string
- **THEN** the page shows `unreachable` and a correlation id, and the connection string appears in neither the page nor the API response

### Requirement: Health checks run in the background
Checks SHALL run every 30 seconds against targets from the server configuration with a 5-second timeout, and the page
SHALL show the last result. Health SHALL NOT call LiteLLM's model-probing `/health`; it SHALL use `/health/liveliness`
and `/health/readiness`.

#### Scenario: Page opened repeatedly
- **WHEN** an admin reloads Health 20 times in a minute
- **THEN** no extra probe runs and no model provider is called

### Requirement: Audit log viewer
The Audit log page SHALL list every change and refused attempt newest first, with the event attributes of the OWASP
Logging Cheat Sheet: when, who (and through which surface), what (action and object), outcome (done or refused) and
the old and new value. It SHALL be filterable by group, source, outcome and time, searchable, and read-only. The same
table SHALL be used for every list page in the plugin.

#### Scenario: Who changed the order
- **WHEN** an admin filters the audit log to "platform"
- **THEN** "Spare order changed" by Ana Kovacs via the web client is listed with outcome "Done" and the old and new order

#### Scenario: Refused attempt listed
- **WHEN** group admin Ana tries to revoke an invite link of "design"
- **THEN** the audit log lists "Invite link revoke" by Ana with outcome "Refused"

### Requirement: Audit values in words
People, groups and accounts in the old and new value of an audit row SHALL be names where KeyConnect has them, and times the usual date text.

#### Scenario: Gift in the audit log
- **WHEN** Ana gives Ben 20% of "Team Claude" until November 28
- **THEN** the row says "account Team Claude; from Ana Kovacs; to Ben Okafor" and "ends Nov 28", with no id and no ISO time

### Requirement: Refused attempts are capped in the audit log
Refused group-admin attempts SHALL be written to the audit log at most 30 times per person per hour; later attempts
SHALL still be refused, without a row.

#### Scenario: Refused attempts do not flood the log
- **WHEN** member Bob calls group-admin routes 35 times within an hour
- **THEN** every call answers 403 and the audit log lists 30 refused attempts by Bob

### Requirement: Plugin values are shown as text
The plugin SHALL render every value from the server (names, error codes, audit values, request details) as text,
never as HTML.

#### Scenario: Markup in an account name
- **WHEN** an account is named `<img src=x onerror=alert(1)>`
- **THEN** the Accounts page shows that text literally and runs no script

### Requirement: Plugin accepts messages only from LiteLLM
The plugin SHALL accept LiteLLM's identity claim only from its parent window with the configured LiteLLM origin, and
SHALL send messages only to that origin. The plugin page SHALL be framable only by the configured LiteLLM origin
(`frame-ancestors`); every other keyconnect-api page SHALL stay `frame-ancestors 'none'`.

#### Scenario: Claim from another window
- **WHEN** a page on another origin posts a `litellm-auth` message to the plugin frame
- **THEN** the plugin ignores it and makes no request

#### Scenario: Plugin framed elsewhere
- **WHEN** a page on another origin frames `https://gateway.<domain>/kc-plugin/`
- **THEN** the browser refuses to show it

### Requirement: Plugin writes are audited and rate-limited
Every plugin write SHALL write an `audit_events` row with the admin, the action, the old and new value and source
"LiteLLM plugin", and SHALL be rate-limited to 60 writes per admin per minute.

#### Scenario: Write burst
- **WHEN** an admin script sends 61 plugin writes in one minute
- **THEN** the 61st gets 429 with Retry-After and is not applied

### Requirement: Admin pages stay quiet and open rows by click
A click anywhere on a plugin list row, or Enter on it, SHALL open its details. An edit the page already shows SHALL
raise no notification. An open drawer, dialog or panel SHALL stay open and in place, without replaying its animation,
when its data updates. A highlighted or expanded row SHALL stay visibly separate from the card below it, also on
hover.

#### Scenario: Row click opens the person
- **WHEN** a realm admin clicks the email cell of Bob's row on People
- **THEN** Bob's drawer opens

#### Scenario: Drawer edit stays put
- **WHEN** a realm admin adds "design" as an ask-only group in Ana's open drawer
- **THEN** the chip appears in the drawer, the drawer stays open without animating again, and no notification appears

#### Scenario: Open health check on hover
- **WHEN** a realm admin hovers an expanded Health check
- **THEN** its header and its detail card remain visibly distinct

### Requirement: Setup takes a few clicks
On a fresh install, the first admin (`KEYCONNECT_FIRST_ADMIN_EMAIL`) SHALL land on the plugin's "Welcome to
KeyConnect" after signing in. Creating the first group and adding the first person SHALL take at most 4 clicks besides
typing, with no command line, Keycloak console or LiteLLM page.

#### Scenario: First admin sets up a team
- **WHEN** the first admin signs in on a fresh install, types "team", selects "Create group", opens "Add people", types "Nina Berg" and nina.berg@northwind.dev and selects "Add person"
- **THEN** Nina is in "team" with a temporary password shown once with "Copy", after at most 4 clicks, and no notification or other page was needed

#### Scenario: Invite link instead
- **WHEN** the first admin picks "Invite link" in "Add people" and selects "Create link"
- **THEN** the link is shown once with "Copy" and the next person can join "team" with it

### Requirement: Every admin page and reported issue has an end-to-end test
Every admin page, the join page, the first-run setup and each UI issue reported in review SHALL have a Playwright test,
written before the fix and failing first, that drives the task in light, dark and on a 375 px phone and checks the
page-wide invariants (overflow, aria, danger actions, animation, notifications, axe WCAG 2.2 AA). The suite SHALL run on
the mock and on the built pages.

#### Scenario: Reported bug gets a test first
- **WHEN** a reviewer reports that a highlighted row melds with the card below it
- **THEN** a test reproducing it is added and fails before the style fix, and passes after it

#### Scenario: Built pages
- **WHEN** CI runs L3 on the test stack
- **THEN** the admin-mock suite runs against the built plugin and web pages and passes

### Requirement: Usage link to the web client metrics
The plugin sidebar SHALL offer a Usage link that opens the web client's metrics with scope "All groups" in a new tab.

#### Scenario: Usage opened
- **WHEN** an admin selects Usage
- **THEN** the web client's metrics open in a new tab with "All groups" selected, signed in with the same Keycloak session

### Requirement: Documentation site checks
The documentation site SHALL be checked in CI: `mkdocs build --strict` passes, every published page is in the
navigation, the built pages contain no unrendered Markdown, every image and internal link resolves, and user pages
contain no em-dashes. A failed check MUST fail the CI run.

#### Scenario: Unrendered checklist
- **WHEN** a page's `- [x]` checklist renders as literal text because the task-list extension is off
- **THEN** the docs check fails and names the page and the unrendered element

#### Scenario: List without a blank line
- **WHEN** a list directly follows a paragraph without a blank line and renders inside the paragraph
- **THEN** the docs check fails and names the page

#### Scenario: Broken link
- **WHEN** a page links to a page or image that does not exist in the built site
- **THEN** the docs check fails and names the page and the link
