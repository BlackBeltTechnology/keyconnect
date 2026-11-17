# subscription-accounts Specification

## Purpose
Let a user connect a subscription they pay for (Claude Pro/Max, Google AI Pro, Kimi Coding, then the other 9router subscription providers) or a pay-per-token API key, keep its login alive on the server, and ask the owner to sign in again only when it truly expires.

## ADDED Requirements

### Requirement: Supported account types
The system SHALL let a user connect Claude, ChatGPT, GitHub Copilot, Gemini, Kimi and Z.ai GLM subscriptions by provider login, and pay-per-token API keys (OpenAI, Anthropic API, DeepSeek, OpenRouter, Mistral) by pasting a key. Provider logins SHALL be delivered in the order Claude Pro/Max, Google AI Pro (Gemini), Kimi Coding, then the rest.

#### Scenario: Provider list in the connect sheet
- **WHEN** a user opens "Connect an account" in the desktop app
- **THEN** the list offers Claude, ChatGPT, GitHub Copilot, Gemini, Kimi, Z.ai GLM and API key
- **AND** the hint reads "Pick the subscription or API you own. You decide later how much others may use."

#### Scenario: Pay-per-token key
- **WHEN** a user picks "API key", chooses DeepSeek and enters a key starting with "sk-"
- **THEN** the account is created as a pay-per-token account
- **AND** the sheet states "For pay-per-token keys you share a dollar amount per week instead of a percentage."

### Requirement: Provider login runs on the server
The server SHALL run every provider OAuth flow: it starts the login, returns the authorize URL, exchanges the code and stores the tokens. The desktop app SHALL only open the system browser, catch the redirect on the loopback port the provider expects, and post the code back. The desktop app SHALL never receive or store provider tokens.

#### Scenario: Browser login for Claude
- **WHEN** a user picks Claude in the connect sheet
- **THEN** the app asks the server to start a login and opens the returned authorize URL in the system browser
- **AND** the app shows "Sign in to Claude in the browser window that just opened. KeyConnect stores the login on the server, never on this computer."

#### Scenario: Code handed to the server
- **WHEN** the provider redirects to the loopback port with an authorization code
- **THEN** the app posts the code to the server and the server exchanges it for tokens
- **AND** no access or refresh token is returned to the app

#### Scenario: Reopen the browser
- **WHEN** the user closes the provider page before finishing and clicks "Reopen browser"
- **THEN** the same pending login opens again in the system browser

### Requirement: Device-code login
For providers that use a device code (GitHub Copilot), the server SHALL request the code and poll for completion; the desktop app SHALL show the verification URL and the code with a "Copy and open" action.

#### Scenario: Copilot device code
- **WHEN** a user picks GitHub Copilot
- **THEN** the app shows "Open github.com/login/device and enter this code:" followed by the code from the server
- **AND** "Copy and open" copies the code and opens the verification URL in the browser

#### Scenario: Device login completes on the server
- **WHEN** the user enters the code on the provider's page
- **THEN** the server's polling receives the tokens and the account is connected without the app handling any token

### Requirement: Pending logins are bound and single-use
A pending provider login SHALL belong to the user who started it and SHALL accept exactly one completion. The server MUST reject a code or callback that does not match a pending login of the calling user, or that was already used.

#### Scenario: Replayed code
- **WHEN** the app posts the same authorization code a second time
- **THEN** the server rejects it and no second account is created

#### Scenario: Another user's login
- **WHEN** a user posts a code for a login started by a different user
- **THEN** the server rejects it and the other user's login stays pending

### Requirement: Connected account is private and routable
A newly connected account SHALL belong to the connecting user and their group, SHALL become routable for its owner as soon as the login completes (see `litellm-admin` for how accounts are stored), and SHALL NOT be shared until the owner chooses (see `quota` for the default limit).

#### Scenario: Connected, not shared
- **WHEN** a Claude login completes
- **THEN** the app shows "Claude connected. Not shared until you choose."
- **AND** the owner's next request for an `anthropic/` model can be served by the new account
- **AND** no other group member's request is served by it

### Requirement: Credentials encrypted and never returned
Provider tokens and API keys SHALL be encrypted at rest on the server and SHALL NOT be returned by any API after they are stored, including to their owner. Tokens SHALL NOT be kept in any file-based token store that refreshes on its own.

#### Scenario: Reading an account
- **WHEN** the owner fetches their account through the API
- **THEN** the response contains the provider, plan, status and windows but no access token, refresh token or API key

#### Scenario: Stored at rest
- **WHEN** the database row for an account is read directly
- **THEN** the token fields hold ciphertext, not the token

### Requirement: Provider definitions are versioned data
Each provider's endpoints, client id, headers and quota endpoint SHALL be versioned data on the server with a contract test per provider. A new or changed provider SHALL ship with a server update and SHALL NOT need a desktop app release.

#### Scenario: Provider endpoint change
- **WHEN** a provider changes its token endpoint and the server's provider definition is updated
- **THEN** existing desktop apps connect and refresh that provider without being updated

#### Scenario: Contract test per provider
- **WHEN** a provider definition is added without a contract test
- **THEN** the test suite fails

### Requirement: Rotation-safe single-flight refresh
The server SHALL refresh each account's token through one refresh at a time per account. Before refreshing it SHALL re-read the stored token and, if a newer one is already stored, adopt it instead of refreshing. A rotated refresh token SHALL replace the old one atomically with the new access token.

#### Scenario: Two workers need a refresh
- **WHEN** two requests find the same Claude token expired at the same moment
- **THEN** exactly one refresh call reaches the provider
- **AND** both requests use the new access token

#### Scenario: Newer token already stored
- **WHEN** a refresh is about to start and the stored token is newer than the one that expired
- **THEN** no refresh call is made and the stored token is used

### Requirement: Keep-alive refresh
The server SHALL refresh every account's token in the background at about 80% of its lifetime, no more often than the provider's minimum interval, with jitter, so that refresh tokens of unused accounts do not expire.

#### Scenario: Unused account stays signed in
- **WHEN** an account has no traffic for longer than its refresh token's idle lifetime
- **THEN** keep-alive refreshes have kept it signed in and its status is still active

#### Scenario: Minimum interval respected
- **WHEN** a provider's minimum refresh interval is 1 hour and 80% of its token lifetime is 30 minutes
- **THEN** keep-alive refreshes for that account are at least 1 hour apart

### Requirement: Fresh token reaches the gateway
After every successful login or refresh the server SHALL write the new access token into the account's gateway deployment, so the gateway always calls the provider with the current token and never refreshes on its own.

#### Scenario: Refresh updates the deployment
- **WHEN** a keep-alive refresh returns a new Claude access token
- **THEN** the next request routed to that account uses the new token

### Requirement: Sign in again on auth failure
When a refresh is rejected by the provider or a provider call fails authentication, the server SHALL mark the account "needs login", stop routing to it, and show it as "Sign in again" to the owner and "{owner} needs to sign in again" to the group. Asks for that account SHALL be disabled until the owner signs in again.

#### Scenario: Refresh token revoked
- **WHEN** the provider rejects the refresh token of Kenji's Claude Pro account
- **THEN** no request is routed to that account
- **AND** Kenji's account row shows the badge "Sign in again"
- **AND** other members see "Kenji needs to sign in again" and the "Ask Kenji" button is disabled

#### Scenario: Signing in again restores the account
- **WHEN** the owner completes a new login for an account marked "needs login"
- **THEN** the account returns to active with its sharing settings and gifts unchanged

### Requirement: Login expiry notification ladder
The system SHALL notify the owner in three steps: refresh failing, login expiring soon, and needs sign-in again. Each step SHALL be an OS notification from the desktop app with one-click sign-in, sent only when the owner has "A login is about to expire" turned on.

#### Scenario: Refresh keeps failing
- **WHEN** keep-alive refreshes for an account fail but the access token is still valid
- **THEN** the owner gets a "refresh failing" notification with a sign-in action

#### Scenario: Notification turned off
- **WHEN** the owner turned off "A login is about to expire"
- **THEN** no expiry notification is shown, and the account row still shows "Sign in again" once it needs login

### Requirement: Disconnect an account
The owner SHALL be able to disconnect an account. Disconnecting SHALL delete its stored credentials and its gateway deployment, end every gift given from it, and remove it from every queue.

#### Scenario: Owner disconnects
- **WHEN** Ben disconnects "Claude Max 20x", which gives Tomás 15%
- **THEN** no further request is routed to that account
- **AND** Tomás's gift from it ends and leaves his queue
- **AND** the stored tokens are deleted
