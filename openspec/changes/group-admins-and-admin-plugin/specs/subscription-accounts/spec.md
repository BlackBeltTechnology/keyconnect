# Spec Delta

## MODIFIED Requirements

### Requirement: Credential checked with one call
Before an API-key account is created keyconnect-api SHALL check the credential with one LiteLLM `/health/test_connection` call (max 16 output tokens) on the cheapest catalog model of the provider or the SageMaker endpoint. An authentication, permission, bad request or unreachable answer refuses: "This doesn't look like a key for this provider." for one key, else "These details were not accepted by <provider>.". A rate limit, timeout or 5xx connects. No catalog model: no check, but an entered base URL SHALL answer `<base URL>/models`: a 401 or 403 refuses as above, and an address that answers without a model list (404, 405, a web page) refuses with "No model list at this address. Check the API base.". An empty list, a timeout or a 5xx connects. When neither call gives a verdict and nothing accepts a connection at the entered base URL, the connect SHALL be refused with "Nobody answers at this address. Check the API base."; for a provider of `seed.yaml` it is tried again, after the others. LiteLLM not answering SHALL be a 503 "Try again", nothing created.

#### Scenario: Wrong key
- **WHEN** the check answers an authentication error for a Groq key
- **THEN** the connect is refused with "This doesn't look like a key for this provider." and no deployment or credential is written

#### Scenario: Provider busy
- **WHEN** the check answers a rate limit
- **THEN** the account connects

#### Scenario: Hand-written keys checked too
- **WHEN** a DeepSeek key is rejected by the check
- **THEN** the DeepSeek connect is refused the same way

#### Scenario: Address that is no model API
- **WHEN** Ben connects an OpenAI-compatible endpoint at `https://llm.example.com/nothing`, which answers 404
- **THEN** the connect is refused with "No model list at this address. Check the API base."

#### Scenario: Nothing listens at the address
- **WHEN** Ben connects an own server, or a Moonshot key with an own API base, at a port nothing listens on
- **THEN** the connect is refused with "Nobody answers at this address. Check the API base." and nothing is created

#### Scenario: LiteLLM down
- **WHEN** Ben connects Groq while LiteLLM does not answer
- **THEN** the answer is 503 "The gateway did not accept the account. Try again."

### Requirement: Claude Code compat risk and switch
Presenting requests as Claude Code may breach Anthropic's consumer terms and risk a ban of the subscription account. The user docs SHALL say why plans can be connected and that using a plan outside the provider's own apps can get the account blocked; they SHALL NOT describe compat or its settings, which are documented in the code only. The admin SHALL be able to turn compat off in the git-managed config file (`compat.claudeCode.enabled: false`). The Claude Code version compat sends SHALL be set by hand; KeyConnect MUST NOT update it automatically.

#### Scenario: Compat turned off
- **WHEN** the admin sets `compat.claudeCode.enabled: false` and pi sends a Messages request routed to a Claude Pro account
- **THEN** the upstream request carries the client's system prompt, tools and headers unchanged apart from the OAuth token and LiteLLM's OAuth beta header
- **AND** no account is reconnected and LiteLLM is not restarted for the change to apply

#### Scenario: Anthropic rejects the request
- **WHEN** Anthropic answers a request on a Claude Max account with HTTP 400 and its own error message
- **THEN** the client receives that status and message unchanged

#### Scenario: Docs name the risk, not the mechanism
- **WHEN** someone reads the published docs
- **THEN** they find that a connected plan can be blocked by its provider, and no description of compat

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

### Requirement: Realm admin disconnects a shared provider
A realm admin SHALL be able to disconnect a provider shared with all groups, key or sign-in, on the plugin's Accounts page
after confirming. Routing to it SHALL stop at once for every group, and its credential and LiteLLM deployment SHALL be
deleted. The name SHALL be free again, and past usage SHALL stay. The page SHALL offer no disconnect for a person's account.

#### Scenario: Wrongly added key
- **WHEN** a realm admin opens "Company DeepSeek key", chooses Disconnect and confirms
- **THEN** no group is served by it any more, its key is deleted, it leaves the list, and the audit log records "Account disconnected" with source "LiteLLM plugin"

#### Scenario: Signed-out account disconnected
- **WHEN** a realm admin disconnects the signed-out "Company ChatGPT"
- **THEN** it leaves the notification and the count in the sidebar

#### Scenario: A person's account
- **WHEN** a realm admin calls the disconnect API of the plugin for Ben's Claude Pro
- **THEN** the server answers 404 and the account stays connected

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

### Requirement: Realm admin shares a sign-in with all groups
A realm admin, and nobody else, SHALL be able to connect a subscription login (Claude, ChatGPT, GitHub Copilot, Gemini,
Kimi) as a provider shared with all groups. The sign-in SHALL start only after the admin confirms the warning that sharing
one plan with the company may break the provider's terms and get it blocked. It SHALL be tried after own accounts and spare
tokens, each group up to its cap: a share of the plan's limits, an even split by default.

#### Scenario: Company Claude for everyone
- **WHEN** a realm admin confirms the terms warning and signs in to Claude in "Add shared provider"
- **THEN** every group can use it after its own accounts and spare tokens, up to its cap, and the audit log names the admin; the sign-in's tokens appear in no answer

#### Scenario: Terms not confirmed
- **WHEN** the API is asked to start a shared Claude sign-in without the confirmed terms warning
- **THEN** it answers 400 and no sign-in starts

#### Scenario: Not a realm admin
- **WHEN** a group admin tries to connect or sign in again to a login shared with all groups
- **THEN** the API answers 403 and nothing changes

### Requirement: Realm admins keep a shared sign-in working
KeyConnect SHALL renew a shared login by itself like any other login. When the provider ends it, KeyConnect SHALL stop
routing to it, notify every realm admin, and let any realm admin sign in again; name, caps and usage SHALL stay. Losing
the realm admin who connected it SHALL NOT stop it.

#### Scenario: Provider ends the sign-in
- **WHEN** the provider refuses to renew "Company ChatGPT"
- **THEN** no request goes to it, every realm admin is notified, a notification "Company ChatGPT is signed out" with "Sign in again" shows on every plugin page, and its row and the sidebar show the error until it is fixed, also after the notification is dismissed

#### Scenario: Many sign-ins end at once
- **WHEN** 10 shared sign-ins end
- **THEN** each realm admin gets one notification "10 shared accounts are signed out" listing 3, and "Show all 10" opens Accounts with exactly those 10

#### Scenario: The notification leaves by itself
- **WHEN** 10 seconds pass without the pointer on the notification
- **THEN** it leaves, while the red count in the sidebar and the red row stay; it never moves the page and lies over dialogs

#### Scenario: One more ends later
- **WHEN** another shared sign-in ends while a plugin page is open
- **THEN** a notification names only that one, without taking the focus, and the count in the sidebar includes both

#### Scenario: Another realm admin signs in again
- **WHEN** a realm admin other than the one who connected it signs in again
- **THEN** all groups can use it again with the same caps, and the audit log names that admin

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
require the admin to confirm. The deploy guide SHALL document the risk.

#### Scenario: Confirm before a Claude group login
- **WHEN** group admin Ana chooses "Claude Max" for a group account
- **THEN** the warning is shown with "Continue" and "Cancel", and the login starts only after "Continue"

### Requirement: Browser sign-in through the desktop app
A provider sign-in started in the web client or the admin plugin SHALL use the provider's device code where it has one.
Otherwise it SHALL hand the sign-in to the desktop app with a `keyconnect://` link; the app catches the provider's callback
and the page continues by itself. "Paste the address instead" SHALL stay available for a computer without the app.

#### Scenario: Claude without pasting
- **WHEN** an admin with the desktop app chooses "Continue with Claude" and signs in
- **THEN** the app receives the callback, the page's dialog closes by itself and the account is connected

#### Scenario: No desktop app
- **WHEN** Ana connects "Claude Max" as a group account on a computer without the app and chooses "Paste the address instead"
- **THEN** the provider's sign-in opens in a new tab, and after she pastes the address she ends up on the account is connected for "platform"

### Requirement: A sign-in link is safe to open
The link SHALL carry only the server's configured public address and a single-use sign-in id valid for 10 minutes, never a token or code. The
app SHALL show the provider, server and target and start only after the user confirms. It SHALL refuse an unknown server,
and the server SHALL refuse a sign-in that another person started.

#### Scenario: Address from the configuration
- **WHEN** `KEYCONNECT_PUBLIC_URL` is `https://kc.example.com` and the page is requested with another Host header
- **THEN** the link names `https://kc.example.com`

#### Scenario: Link to another server
- **WHEN** the app is signed in to one server and the link names another
- **THEN** the app asks to switch first and posts no callback to the other server before that

#### Scenario: Link from someone else
- **WHEN** Eve sends Ben a sign-in link that Eve started and Ben opens it in his app
- **THEN** the server answers 403, no provider page opens and nothing is connected

#### Scenario: Cancelled on the page
- **WHEN** Ana cancels the dialog while the provider's page is still open and then signs in there
- **THEN** the server refuses the redirect and nothing is connected

#### Scenario: Role lost meanwhile
- **WHEN** Ana stops being a group admin before the app posts the redirect
- **THEN** the server answers 403 and nothing is connected
