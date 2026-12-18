# Spec Delta

## ADDED Requirements

### Requirement: Realm admin connects a provider shared with all groups
A realm admin SHALL be able to connect a pay-per-token provider account (API key) in the plugin's Accounts and
providers page and mark it "Shared with all groups". It SHALL be one LiteLLM deployment with no owner and SHALL use the
same connect checks as any account ("Credential checked with one call", "User-entered provider endpoints"). Its name
SHALL follow "Account names" among shared providers, defaulting to "<Provider> (shared)". Only a realm admin SHALL
create, edit, pause or disconnect it.

#### Scenario: Company DeepSeek key for everyone
- **WHEN** a realm admin connects a DeepSeek key with "Shared with all groups" and a weekly budget of $200
- **THEN** members of every group can be served by it, and it shows as "Shared with all groups" in each group's account list

#### Scenario: Group admin tries to pause it
- **WHEN** group admin Ana calls the pause API for the shared DeepSeek account
- **THEN** the server answers 403 and the account stays active

### Requirement: Shared providers are last in the order and capped per group
A shared provider SHALL be tried only after the member's own accounts and the group's spare tokens. Each group SHALL be
capped at a share of the shared account's weekly budget, default 100% divided by the number of groups and set per
group by the realm admin. A group at its cap SHALL get the typed "out of capacity" refusal of quota, never a silent drop.

#### Scenario: One group cannot use it all
- **WHEN** the shared key has $200 a week, there are 4 groups and "data" has spent $50 this week
- **THEN** the next "data" request that would use the shared key is refused with the retry time, and the other groups are still served

#### Scenario: Own accounts first
- **WHEN** Bob has his own Claude Pro with room left
- **THEN** his request is served by his Claude Pro and the shared key is not used

#### Scenario: New group gets an even share
- **WHEN** the shared key splits evenly between 4 groups and a realm admin creates group "research"
- **THEN** each of the 5 groups may use 20% of the weekly budget, and "research" members can be served by it

### Requirement: Subscription logins are not shared with all groups
A subscription login (Claude, ChatGPT, GitHub Copilot, Gemini, Kimi) SHALL NOT be marked "Shared with all groups",
because one personal plan used by a whole company breaks the provider's terms and risks a ban.

#### Scenario: Claude Max refused
- **WHEN** a realm admin tries to share a Claude Max login with all groups
- **THEN** the option is not offered, and the API answers 422 "Subscription logins can't be shared with all groups"

### Requirement: Shared provider keys stay secret
A shared provider's key SHALL follow "Credentials encrypted and never returned": the plugin SHALL show only the last 4
characters, and the key SHALL appear in no API response, log, audit row or browser storage. Changing the base URL SHALL
require entering the key again.

#### Scenario: Base URL changed
- **WHEN** a realm admin changes the shared key's base URL
- **THEN** the form asks for the key again and the old key is not sent to the new URL

### Requirement: Group accounts managed by admins
A group admin SHALL be able to connect a provider account (API key or subscription login) for their own group, and a
realm admin for any group. A group account belongs to the group, not a person, and is used only through the group's
spare tokens, up to 100% by default (settable from 10%). Only that group's admins and realm admins SHALL change it,
each change audited.

#### Scenario: Group admin connects a team key
- **WHEN** group admin Ana connects an OpenAI API key for "platform" as a group account
- **THEN** "platform" members' requests that reach the spare tokens can use it up to 100%, and it shows "Managed by Ana Kovacs" in the group's account list

#### Scenario: Another group's account
- **WHEN** group admin Ana tries to connect, pause or sign in again an account of group "data"
- **THEN** the server answers 403 and nothing changes

#### Scenario: Member tries to change it
- **WHEN** member Bob calls the rename API for a "platform" group account
- **THEN** the server answers 403 and the name is unchanged

### Requirement: Admins sign group accounts in again
A group account needing a new sign-in ("Sign in again only on a revoked grant") SHALL notify every admin of its group
in the web client and the desktop app ("Login expiry notification ladder", sent to them instead of an owner). Any of
them can sign it in again; the first to finish clears it for all.

#### Scenario: Shared Claude login expired
- **WHEN** the "platform" group account "Team Claude" is rejected with `invalid_grant`
- **THEN** Ana and the other "platform" group admins get "Team Claude needs to sign in again" with a sign-in action, and after Ana signs in it routes again for the group

### Requirement: Subscription logins as group accounts carry the provider-terms risk
Connecting a subscription login (Claude, ChatGPT, GitHub Copilot, Gemini, Kimi) as a group account SHALL show, before
the login starts, "A personal plan used by a whole group may break <provider>'s terms and get the plan blocked." and
require the admin to confirm. The deploy guide SHALL document the risk. Subscription logins SHALL still never be shared
with all groups.

#### Scenario: Confirm before a Claude group login
- **WHEN** group admin Ana chooses "Claude Max" for a group account
- **THEN** the warning is shown with "Continue" and "Cancel", and the login starts only after "Continue"

### Requirement: Group account login from the web client
A group account login started in the web client SHALL use the provider's device code where it has one, and otherwise
the authorization link with "Paste the address you end up on" (the web client cannot receive the provider's loopback
redirect); the desktop app MAY also connect group accounts for admins with its normal loopback login.

#### Scenario: Claude login in the web client
- **WHEN** Ana connects "Claude Max" as a group account in the web client
- **THEN** the provider's sign-in opens in a new tab, and after she pastes the address she ends up on the account is connected for "platform"

