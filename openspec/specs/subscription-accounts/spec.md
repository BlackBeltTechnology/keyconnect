# subscription-accounts Specification

## Purpose
Let a user connect a subscription they pay for (in v1 Claude, ChatGPT, GitHub Copilot, Gemini, Kimi and Z.ai GLM; the rest of 9router's providers come in later changes, one per provider) or a pay-per-token API key, keep its login alive on the server, and ask the owner to sign in again only when the provider has truly revoked it.

## Requirements

### Requirement: Supported account types
The system SHALL let a user connect Claude, ChatGPT, GitHub Copilot, Gemini and Kimi subscriptions by provider login, Z.ai GLM Coding Plan by pasting its key (no OAuth login), and every chat provider LiteLLM supports with its credentials (see "Every LiteLLM provider is connectable"). Subscription logins SHALL stay a closed list; other 9router logins come in later changes, one per provider. Provider logins SHALL be delivered in the order Claude Pro/Max, Google AI Pro (Gemini), Kimi Coding, then the rest.

#### Scenario: Provider list in the connect sheet
- **WHEN** a user opens "Connect an account" in the desktop app
- **THEN** "Sign in with your plan" offers Claude, ChatGPT, GitHub Copilot, Gemini and Kimi, and "Use an API key" offers Z.ai GLM Coding Plan, Z.ai API and the other API-key providers
- **AND** no other subscription login is offered
- **AND** the hint reads "Pick the subscription or API you own. You decide later how much others may use."

#### Scenario: Pay-per-token key
- **WHEN** a user picks "API key", chooses DeepSeek, enters a key starting with "sk-" and a weekly budget of $50
- **THEN** the account is created with plan type `metered` and a $50 weekly budget
- **AND** the sheet states "For pay-per-token keys you share a dollar amount per 7 days instead of a percentage."

#### Scenario: Z.ai GLM is a key paste
- **WHEN** a user connects Z.ai GLM Coding Plan with the key of a plan
- **THEN** no provider login starts; the pasted key creates an account with plan type `subscription_window` served at Z.ai's Anthropic-compatible endpoint

#### Scenario: Pay-per-use Z.ai key in the plan entry
- **WHEN** a user pastes a Z.ai key into "Z.ai GLM Coding Plan" and Z.ai answers that the key has no coding plan
- **THEN** the connect is refused with "This key has no GLM Coding Plan. Connect it as Z.ai API instead." and nothing is created

#### Scenario: Mistyped key in the plan entry
- **WHEN** a user pastes a wrong key into "Z.ai GLM Coding Plan"
- **THEN** the connect is refused with "This doesn't look like a key for this provider."

#### Scenario: Z.ai API
- **WHEN** a user connects "Z.ai API" with a key and a $20 weekly budget
- **THEN** the account is `metered` and uses LiteLLM's own Z.ai route and prices
- **AND** a conversation started on a Z.ai plan never moves to it, nor back

### Requirement: Every LiteLLM provider is connectable
Every chat provider in the pinned LiteLLM's provider list SHALL be connectable with a definition generated at startup and after each catalog download from LiteLLM's provider list, its credential fields and models.dev provider data (name, key variable, API URL): login api_key, plan metered, family = id. Hand-written definitions SHALL win: a provider they serve is not generated; a taken id gets `_api`. A hand-written plan does not claim its provider: the pay-per-use entry is generated next to it. LiteLLM's own logins, non-chat providers and providers that can't answer any chat request through LiteLLM with the credentials the form can ask for SHALL be skipped; each of the latter is named with its reason.

#### Scenario: Generated from the pinned LiteLLM
- **WHEN** keyconnect-api starts on the pinned LiteLLM with no account connected
- **THEN** `/api/app/providers` lists the 11 hand-written ones and one generated per remaining chat provider (Groq, Together AI, Amazon Bedrock, Vertex AI, Azure, Ollama and the rest), each with `generated` true or false
- **AND** no generated OpenAI, Anthropic, DeepSeek, Mistral, OpenRouter, ChatGPT or GitHub Copilot entry exists, and Google AI Studio is `gemini_api` next to the Gemini subscription and Z.ai API is `zai_api` next to the Z.ai plan

#### Scenario: New version only on change
- **WHEN** a catalog download changes the models.dev name of Groq and nothing else changes
- **THEN** exactly one new `groq` definition version is stored and connected Groq accounts keep working; the next unchanged run stores none

#### Scenario: Provider dropped by LiteLLM
- **WHEN** a LiteLLM update no longer lists Groq
- **THEN** Groq is no longer offered in the Connect sheet and connected Groq accounts keep working

#### Scenario: Connect a generated provider
- **WHEN** Ben connects Groq with a key and a $20 weekly budget
- **THEN** one wildcard deployment `groq/*` holds the key, the account is `metered` and allows every catalog Groq model
- **AND** a provider with no catalog model still connects and allows what its OpenAI-style `/models` lists (the known endpoint's, or the entered one's under the base-URL rules)

#### Scenario: Provider that can't answer
- **WHEN** every request to a provider fails inside LiteLLM before it is sent, such as Predibase, whose tenant the form can't ask for
- **THEN** it is not offered, and the release check fails if it is

#### Scenario: Address needed
- **WHEN** Ben connects Heroku without an API base
- **THEN** the form asks for it

### Requirement: Provider credential form
A generated definition's form SHALL be LiteLLM's own credential fields for the provider (its Admin UI form) with kind secret, text, url, json or select, minus fields that use the gateway host's identity or files (AWS profile, role, session, web identity token, token URLs). Without a base URL to enter, at least one secret SHALL be filled. Every value is sealed like an API key, never returned or logged. One-key providers are "straightforward".

#### Scenario: Bedrock keys
- **WHEN** Ben connects Amazon Bedrock with an access key id, secret access key and region
- **THEN** the deployment's `litellm_params` hold exactly those three values and no `api_key`
- **AND** a form with only the region is refused with "Enter AWS Access Key ID."

#### Scenario: Vertex AI service account
- **WHEN** Ben enters a project, a location and a service-account file that is not JSON
- **THEN** the connect is refused with "Vertex Credentials must be the JSON file's content."

#### Scenario: Fields that would use the gateway's identity
- **WHEN** a connect for Bedrock posts `aws_role_name`
- **THEN** it is refused as an unknown field and no deployment is written

#### Scenario: SageMaker endpoint
- **WHEN** Ben connects SageMaker with an endpoint name and AWS keys
- **THEN** the account allows exactly `sagemaker_chat/<endpoint>`

### Requirement: Credential checked before an account is created
Before an API-key account is created keyconnect-api SHALL check the credential with a LiteLLM `/health/test_connection` call (max 16 output tokens) on the cheapest catalog chat model of the provider or the SageMaker endpoint. An authentication error or missing credit SHALL end the check. Missing credit is a 402, a 429 with a provider code for an empty balance (`insufficient_quota`, Z.ai 1113) or, where the gateway keeps only the message, OpenAI's or Z.ai's sentence for that code, or another 4xx that says the credit balance is too low or insufficient; it is decided before the rate-limit rule and SHALL refuse with "<provider> accepted the key but says it has no credit left. Add credit there and try again.", without the provider's text. After any other refusal up to 3 more chat models, spread over the price range, SHALL be asked, within 60 seconds in all, before the credential counts as refused. Each call SHALL carry a fresh `litellm_session_id`, which is not stored with the account. An authentication, permission, bad request or unreachable answer refuses: "This doesn't look like a key for this provider." for one key, else "These details were not accepted by <provider>.". A rate limit, timeout or 5xx as the first answer connects. No catalog model: no check, but an entered base URL SHALL answer `<base URL>/models`: a 401 or 403 refuses as above, and an address that answers without a model list (404, 405, a web page) refuses with "No model list at this address. Check the API base.". An empty list, a timeout or a 5xx connects. When neither call gives a verdict and nothing accepts a connection at the entered base URL, the connect SHALL be refused with "Nobody answers at this address. Check the API base."; for a provider of `seed.yaml` it is tried again, after the others. LiteLLM not answering SHALL be a 503 "Try again", nothing created.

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

#### Scenario: Provider that requires a session id
- **WHEN** Ben connects a valid OpenCode Go key and OpenCode refuses requests without a session id
- **THEN** the check is answered and the account connects

#### Scenario: Cheapest model not in the plan
- **WHEN** OpenCode answers "Model isn't included" for the first model and answers the second one
- **THEN** the account connects

#### Scenario: Own server with an embedding model
- **WHEN** the cheapest model of the catalog is an embedding model
- **THEN** it is not asked

#### Scenario: Rate limit that mentions billing
- **WHEN** the check answers Google's per-minute 429 "You exceeded your current quota, please check your plan and billing details" without a code for an empty balance
- **THEN** the account connects

#### Scenario: Key without credit
- **WHEN** the check answers 429 "insufficient_quota: You exceeded your current quota, please check your plan and billing details" for an OpenAI key
- **THEN** the connect is refused with "OpenAI API accepted the key but says it has no credit left. Add credit there and try again." and nothing is created

### Requirement: User-entered provider endpoints
An entered base URL SHALL be https with every resolved address public. http, loopback, link-local, RFC 1918 and single-label (compose service) hosts SHALL be refused unless the host, a `.suffix` or a CIDR is in `connect.allowedBaseHosts` of the git-managed config file. keyconnect-api checks at connect; the routing strategy SHALL re-resolve and re-check before each request to such a deployment (DNS rebinding) and refuse with 502.

#### Scenario: LAN Ollama
- **WHEN** Ben connects Ollama at `http://10.0.0.5:11434` and the allowlist is empty
- **THEN** the connect is refused naming the address; with `10.0.0.0/24` allowlisted it connects

#### Scenario: Compose service name
- **WHEN** Ben enters `https://redis-kc:6379` as a base URL
- **THEN** the connect is refused

#### Scenario: Host rebinds to a private address
- **WHEN** an allowed public endpoint later resolves to `127.0.0.1`
- **THEN** the next request to that account is refused with 502 `keyconnect_base_refused` and the provider is not called

### Requirement: Who signs in per provider
keyconnect-api SHALL perform every provider login and write the resulting credential into the account's gateway deployment: Claude Pro/Max by OAuth (access token `sk-ant-oat...`), ChatGPT/Codex by OAuth, GitHub Copilot by device code for the GitHub token followed by keyconnect-api's own Copilot token exchange, Gemini, Kimi and others per provider definition, and API-key accounts and Z.ai GLM by the pasted key. LiteLLM's own logins and token exchanges MUST NOT be used (see `gateway-runtime`).

#### Scenario: Claude token in the deployment
- **WHEN** a Claude Pro login completes
- **THEN** the account's deployment holds the Claude access token starting with `sk-ant-oat` as its key

#### Scenario: ChatGPT without LiteLLM's authenticator
- **WHEN** a ChatGPT login completes
- **THEN** the token comes from keyconnect-api's OAuth flow and no LiteLLM local auth file is created or read

#### Scenario: Copilot token exchange
- **WHEN** a GitHub Copilot device-code login completes
- **THEN** keyconnect-api exchanges the GitHub token for a Copilot token and writes only the short-lived Copilot token into the deployment
- **AND** the GitHub token stays encrypted in the KeyConnect database

### Requirement: Claude logins add only Claude Code compat
For Claude subscriptions KeyConnect SHALL sign in, store and refresh the token, and write it into the deployment. Beyond that it SHALL add only Claude Code compat, on by default for Claude subscription accounts (`gateway-runtime` "Claude Code compat for Claude subscriptions"). It MUST NOT rename tools or add anything else; any further requirement of Anthropic is the harness's job. Provider rejections pass through unchanged (`gateway-runtime`).

#### Scenario: Request sent as the client wrote it plus compat
- **WHEN** pi sends a Messages request that is routed to a Claude Pro account
- **THEN** the upstream request carries Claude Code's identity block first, then the client's system prompt, tools and headers unchanged, apart from the OAuth token, LiteLLM's OAuth beta header and Claude Code compat's headers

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

### Requirement: Provider login runs on the server
The server SHALL run every provider OAuth flow: it starts the login, returns the authorize URL, exchanges the code and stores the tokens. The desktop app SHALL only open the system browser, catch the redirect on the loopback port the provider expects, and post the full redirect URL to the server. The desktop app MUST never receive or store provider tokens.

#### Scenario: Browser login for Claude
- **WHEN** a user picks Claude in the connect sheet
- **THEN** the app asks the server to start a login and opens the returned authorize URL in the system browser
- **AND** the app shows "Sign in to Claude in the browser window that just opened. KeyConnect stores the login on the server, never on this computer."

#### Scenario: Redirect handed to the server
- **WHEN** the provider redirects to the loopback port with an authorization code
- **THEN** the app posts the full redirect URL to the server and the server exchanges the code for tokens
- **AND** no access or refresh token is returned to the app

#### Scenario: Reopen the browser
- **WHEN** the user closes the provider page before finishing and clicks "Reopen browser"
- **THEN** the same pending login opens again in the system browser

### Requirement: PKCE and bound state for pending logins
Every provider OAuth login SHALL use S256 PKCE with the verifier held only by keyconnect-api. Its `state` SHALL be bound to the calling user and the pending login, accepted exactly once, and expire after 10 minutes. A user SHALL have at most 3 pending logins. The server MUST reject a redirect whose state is unknown, used, expired or belongs to another user.

#### Scenario: Replayed redirect
- **WHEN** the app posts the same redirect URL a second time
- **THEN** the server rejects it and no second account is created

#### Scenario: Another user's login
- **WHEN** a user posts a redirect URL whose state belongs to a login started by a different user
- **THEN** the server rejects it and the other user's login stays pending

#### Scenario: Expired login
- **WHEN** a redirect URL arrives 11 minutes after its login was started
- **THEN** the server rejects it and the user must start the login again

#### Scenario: Fourth pending login
- **WHEN** a user with 3 pending logins starts another one
- **THEN** the server rejects the new login

### Requirement: Redirect matches the provider loopback
The server SHALL accept a posted redirect URL only when its port and path match the provider definition, its host is `localhost`, `127.0.0.1` or `[::1]`, and its state is valid. The desktop app SHALL listen on both 127.0.0.1 and ::1 on the provider's port.

#### Scenario: Matching redirect
- **WHEN** the app posts `http://localhost:1455/auth/callback?code=abc&state=s1` for a ChatGPT login whose definition uses `localhost:1455/auth/callback`
- **THEN** the server accepts it and exchanges the code

#### Scenario: Wrong path
- **WHEN** the app posts `http://localhost:1455/other?code=abc&state=s1` for the same login
- **THEN** the server rejects it and the login stays pending

#### Scenario: IPv6 loopback
- **WHEN** the browser redirects to `http://[::1]:1455/auth/callback?code=abc&state=s1` and the app posts that URL for the same login
- **THEN** the server accepts it and exchanges the code

#### Scenario: Foreign host
- **WHEN** the app posts `http://example.com:1455/auth/callback?code=abc&state=s1` for the same login
- **THEN** the server rejects it and the login stays pending

### Requirement: Busy loopback port
The start-login response SHALL carry the loopback port and redirect URI from the provider definition, and the desktop app SHALL listen on that port. When the port is in use, the desktop app SHALL show "Port N is in use by another program" with N the port number, and SHALL offer device-code login when the provider definition supports it. A port that is busy on only one of 127.0.0.1 and ::1 SHALL count as busy.

#### Scenario: Port taken
- **WHEN** a user starts a ChatGPT login whose start-login response names port 1455 and redirect URI `http://localhost:1455/auth/callback`, and port 1455 is held by another program
- **THEN** the app shows "Port 1455 is in use by another program"

#### Scenario: Busy on one address only
- **WHEN** port 1455 is free on 127.0.0.1 but held by another program on ::1
- **THEN** the app shows "Port 1455 is in use by another program"

#### Scenario: Device code offered
- **WHEN** the loopback port is busy for a provider whose definition supports device code
- **THEN** the app offers device-code login for that provider

### Requirement: Device-code login
For providers that use a device code (GitHub Copilot), the server SHALL request the code and poll for completion; the desktop app SHALL show the verification URL and the code with a "Copy and open" action. Polling SHALL follow RFC 8628: `slow_down` adds 5 seconds to the interval and polling stops at `expires_in`. Then the app SHALL show "The code expired, start again", or "Sign-in was denied" on a denial. A device-code login SHALL count toward the 3 pending logins.

#### Scenario: Copilot device code
- **WHEN** a user picks GitHub Copilot
- **THEN** the app shows "Open github.com/login/device and enter this code:" followed by the code from the server
- **AND** "Copy and open" copies the code and opens the verification URL in the browser

#### Scenario: Device login completes on the server
- **WHEN** the user enters the code on the provider's page
- **THEN** the server's polling receives the tokens and the account is connected without the app handling any token

#### Scenario: Slow down
- **WHEN** the provider's poll interval is 5 seconds and it answers `slow_down`
- **THEN** the server's next poll comes 10 seconds after the previous one

#### Scenario: Code expired
- **WHEN** the device code's `expires_in` of 900 seconds passes without the user entering it
- **THEN** the server stops polling, no account is created and the app shows "The code expired, start again"

#### Scenario: Device login counts as pending
- **WHEN** a user with 2 pending browser logins starts a Copilot device-code login and then another login
- **THEN** the device-code login is accepted and the next login is rejected

### Requirement: Provider account identity
The server SHALL store the provider account id (subject or email) of every connected account. A login for an existing account MUST match that id, and the same provider account MUST NOT be connected twice anywhere in the deployment. The duplicate check SHALL run only after the provider login completes and the id is known, answer with one generic message, and be audited. A user SHALL get at most 5 duplicate answers per rolling hour; the 6th attempt SHALL get HTTP 429 and be audited.

#### Scenario: Different account on sign-in again
- **WHEN** Kenji signs in again to his Claude Pro account but completes the login as a different Claude account
- **THEN** the server rejects it with "This is a different account; connect it as a new account"
- **AND** the stored account, its sharing settings and gifts are unchanged

#### Scenario: Same subscription connected twice
- **WHEN** Priya connects a Claude account whose provider account id is already connected by Ben in another group
- **THEN** the server rejects the connection with "This account can't be connected here" and no second account is created
- **AND** the message names no owner and no group
- **AND** the attempt is written to the audit log

#### Scenario: Sixth duplicate attempt
- **WHEN** Priya got the duplicate answer 5 times in the last 50 minutes and completes another login for an already connected account
- **THEN** the server answers HTTP 429 and the attempt is written to the audit log

#### Scenario: No check before login
- **WHEN** Priya starts a Claude login and has not completed it at the provider
- **THEN** the server answers nothing about whether that provider account is already connected

### Requirement: Connected account is private and routable
A newly connected account SHALL belong to the connecting user and their group and SHALL become routable for its owner as soon as the login completes (see `litellm-admin` for how accounts are stored). It SHALL start with sharing off and the limit set as defined in `quota`.

#### Scenario: Connected, not shared
- **WHEN** a Claude login completes
- **THEN** the app shows "Claude connected. Not shared until you choose."
- **AND** the owner's next request for an `anthropic/` model can be served by the new account
- **AND** no other group member's request is served by it

#### Scenario: Connected account in LiteLLM's model list
- **WHEN** an admin opens LiteLLM's model list (`/model/info`) after a Claude login completed
- **THEN** the account is one `anthropic/*` deployment whose expansion lists only Anthropic's own model ids (no reseller copy such as `anthropic/azure/claude-sonnet-4-5`, no `:batch` id, no OpenRouter spelling such as `claude-haiku-4.5` and no OpenRouter-only id, no model of another family served through the same dialect such as `anthropic/glm-4.6`)
- **AND** a connected API-key account of a generated provider whose models.dev id differs from LiteLLM's (Gemini API `gemini/*`, Together `together_ai/*`) lists models.dev's new models of that provider under LiteLLM's id
- **AND** the account's own allowed models are its `kc_models` (see gateway-runtime "Per-account model allow-list")

### Requirement: Weekly budget at connect
The server MUST NOT save a `metered` or `prepaid` account without a weekly budget in whole dollars from $1 to $100,000 (see `quota`); an empty, zero, negative, fractional or larger budget SHALL be refused. Connecting SHALL NOT ask for a monthly subscription fee for any plan; a fee an older app still sends SHALL be ignored, never stored and never refused (the fee comes from the detected plan, see "Plan fee from the detected plan").

#### Scenario: Budget missing
- **WHEN** a client connects an OpenAI API key account without a weekly budget
- **THEN** the server rejects it and no account is created

#### Scenario: Budget out of range
- **WHEN** a client connects a DeepSeek key with a weekly budget of $0, of $49.50 or of $100,001
- **THEN** the server refuses each and no account is created
- **AND** a budget of $1 or of $100,000 is accepted

#### Scenario: Fee sent by an older app
- **WHEN** an older app connects a DeepSeek key with a weekly budget of $10 and a fee of $19.99 (or of -$1)
- **THEN** the account is created with no fee

### Requirement: Plan fee from the detected plan
The monthly fee of an account SHALL come from the plan the provider login reports, through a plan to USD-per-month table in the provider definition (`plans`: where the login tells the plan, plan names, US list prices billed monthly, pricing page and check date). An unlisted plan, a plan without a single price or a failed detection SHALL leave the fee unknown and SHALL NOT block the connect. Signing in again SHALL read the plan again.

#### Scenario: Claude Max priced from the profile
- **WHEN** Ben connects a Claude account whose profile says `default_claude_max_5x`
- **THEN** the account's plan is "Max" and its fee is $100
- **AND** Metrics show "Value this month" with "for $100.00 fee"

#### Scenario: Unknown plan
- **WHEN** Ben connects a ChatGPT Pro account, or the Claude profile call fails
- **THEN** the account connects with no fee and Metrics show "Value this month" without a fee line

### Requirement: Plan price tables
In v1 the definitions SHALL price: Claude from the OAuth profile `organization.rate_limit_tier` (Pro $20, Max $100, Ultra $200); ChatGPT from the access token claim `chatgpt_plan_type` (Go $8, Plus $20; Pro has several prices and stays unknown); Gemini from Code Assist `loadCodeAssist` (AI Pro $19.99; AI Ultra unknown). Other providers have no table and an unknown fee.

#### Scenario: ChatGPT Plus
- **WHEN** Ben connects a ChatGPT account whose token says `plus`
- **THEN** the account's plan is "Plus" and its fee is $20

### Requirement: Owner plan fee
The owner MAY set the fee later in the account's settings ("Plan fee", $0 to $100,000 with cents); detection SHALL NOT overwrite it, and clearing it SHALL return to the detected price or unknown. Accounts connected before plan detection SHALL have their plan read once: a fee equal to the default the connect sheet used to prefill (Claude, ChatGPT, Gemini $20, Copilot $10, Kimi $19, Z.ai GLM $15) SHALL be replaced by the detected price or unknown; any other fee is kept as the owner's.

#### Scenario: Owner corrects the fee
- **WHEN** Ben sets the plan fee of his Claude Max account to $90.50, signs in again, then clears the field
- **THEN** the fee is $90.50 after the sign-in and $100 again after clearing

#### Scenario: Prefilled default replaced
- **WHEN** an account connected before plan detection has the prefilled fee $20 and its Claude profile says `default_claude_max_20x`
- **THEN** its fee becomes $200; an account with a typed fee of $90 keeps $90

### Requirement: Account names
Every account SHALL have a name (`label`), its title wherever it appears: own cards and queue, asks and gifts, notifications, the web client, KPIs and LiteLLM `model_info.kc_label`. A new account SHALL get the name chosen at connect, else the provider name numbered from 2 when the owner has it ("Claude", "Claude 2"); never the provider email. The provider (with its plan) SHALL show under the name; the provider email only to the owner.

#### Scenario: Default names
- **WHEN** Ben connects two Claude accounts without choosing names
- **THEN** they are named "Claude" and "Claude 2", and neither name contains the provider email

### Requirement: Rename an account
The owner MAY rename an account (inline on its card): names are trimmed, 1 to 40 characters, without control or invisible formatting characters, unique per owner without regard to case. A rename SHALL reach `kc_label` and every view. Sentences for other people SHALL write a chosen name with its provider ("Ben's 'Work' (Claude)") and a default name as is ("Ben's Claude 2").

#### Scenario: Rename
- **WHEN** Ben renames "Claude 2" to " Work " and then tries to rename "Claude" to "work"
- **THEN** the first is saved as "Work" and the second is refused with "You already have an account named 'Work'."

### Requirement: Several accounts of one provider
A person SHALL be able to connect several accounts of one provider; the connect sheet SHALL always offer every provider. Before a second login of a provider that reuses the browser session (Claude on claude.ai, ChatGPT on chatgpt.com) the sheet SHALL show the sign-out hint; a provider with an account chooser (Google `prompt=select_account consent`) SHALL show it on every login instead.

#### Scenario: Second Claude account, same browser session
- **WHEN** Ben, who has "Claude" connected, connects Claude again and the browser signs in with the same claude.ai session
- **THEN** the sheet shows "This Claude account (ben@example.com) is already connected as 'Claude'. To add another one, sign out of claude.ai in your browser first, or use another browser profile." naming the email Anthropic returned for this login
- **AND** no second account is created

#### Scenario: Second Claude account, another identity
- **WHEN** Ben signs out of claude.ai and connects Claude again with another Claude account
- **THEN** the account is created as "Claude 2"

#### Scenario: Every login kind takes a second account
- **WHEN** Ben connects a second account of a browser provider (Claude, ChatGPT, Gemini), a device-code provider (GitHub Copilot, Kimi) or an API-key provider (a different key)
- **THEN** both are connected, named "<Provider>" and "<Provider> 2"
- **AND** the same identity again (the same key) is refused with "This <Provider> account (<email or login>) is already connected as '<name>'." ("This key is already connected as '<name>'." for keys); without an email or login from the provider (Kimi) the parenthesis is left out

#### Scenario: No account chooser at Claude
- **WHEN** the Claude authorize URL is built
- **THEN** it carries no `prompt` parameter: claude.ai documents no account chooser (`prompt=select_account` / `login` is not supported; the Claude Code request for it, anthropics/claude-code#87922, was closed unimplemented), so the sign-out hint and the copyable sign-in link for a private window cover a second account

### Requirement: Provider email shown to the owner
The server SHALL store the email the provider returns at connect (`identity.emailPath`; GitHub: the login when the email is private, `identity.loginPath`) as the account's provider email, shown to the owner only, never to the group. An account without one SHALL get it on its next successful token refresh (the refresh answer, else the profile endpoint `identity.profile` or the userinfo URL) or from a refused login of the owner's own identity.

#### Scenario: Account connected before emails were stored
- **WHEN** the access token of Ben's "Claude1" without a stored email is refreshed
- **THEN** its provider email is the refresh answer's `account.email_address`, or the profile endpoint's when the answer has none
- **AND** Ben sees it under the account name

#### Scenario: Refused login names the account
- **WHEN** Ben's login is refused for the identity of "Claude1", which has no stored email
- **THEN** the message names the email of this login and "Claude1" stores it

### Requirement: Same identity connected again
When a login returns an identity the same person already connected, the answer SHALL name the account and the email (or login) returned for this login: "This Claude account (<email>) is already connected as '<name>'." plus "To add another one, sign out of claude.ai in your browser first, or use another browser profile." (chooser providers: "To add another one, choose a different account when you sign in."). An identity connected by someone else SHALL keep "This account can't be connected here".

#### Scenario: Someone else's identity
- **WHEN** Priya connects the Claude account Ben already connected
- **THEN** she sees "This account can't be connected here" and not Ben's account name

### Requirement: Credentials encrypted and never returned
Provider tokens and API keys SHALL be encrypted at rest in the KeyConnect database and MUST NOT be returned by any KeyConnect API after they are stored, including to their owner. Tokens MUST NOT be kept in any file-based token store that refreshes on its own.

#### Scenario: Reading an account
- **WHEN** the owner fetches their account through the API
- **THEN** the response contains the provider, plan, status and windows but no access token, refresh token or API key

#### Scenario: Stored at rest
- **WHEN** the KeyConnect database row for an account is read directly
- **THEN** the token fields hold ciphertext, not the token

### Requirement: Provider definitions are versioned data
Each provider's endpoints, client id, loopback host and path, headers and quota endpoint SHALL be versioned data on the server with a contract test per provider. A new or changed provider SHALL ship with a server update and MUST NOT need a desktop app release.

#### Scenario: Provider endpoint change
- **WHEN** a provider changes its token endpoint and the server's provider definition is updated
- **THEN** existing desktop apps connect and refresh that provider without being updated

#### Scenario: Contract test per provider
- **WHEN** a provider definition is added without a contract test
- **THEN** the test suite fails

### Requirement: Access token refresh timing
The server SHALL refresh the access token of an account that served a request since its last refresh when the token reaches 80% of its lifetime. No refresh SHALL run in the request path: the routing strategy SHALL skip an account whose access token is past expiry, send the request to the next source and ask keyconnect-api to refresh it in the background. When no other source can take the request, the strategy SHALL wait for that background refresh, at most 10 seconds, and then serve the request from the refreshed account; without a new token by then the request is refused as before. A provider's minimum refresh interval MUST NOT delay a refresh the access token needs.

#### Scenario: Refresh at 80 percent
- **WHEN** an account in use has an access token with an 8-hour lifetime
- **THEN** the server refreshes it 6 hours 24 minutes after it was issued

#### Scenario: Expired on first use
- **WHEN** an idle account's access token expired 2 hours ago and it is the first item in Priya's queue that serves her model
- **THEN** the request is sent to the next source in her queue without waiting
- **AND** keyconnect-api refreshes the token in the background and the account is routable again once the new token is written

#### Scenario: Expired on first use, no other source
- **WHEN** Ben's only Claude account has been idle overnight, its access token expired, and Ben sends a request
- **THEN** keyconnect-api refreshes the token in the background while the request waits
- **AND** the request is served from that account once the new token is written, within 10 seconds

#### Scenario: Minimum interval does not block
- **WHEN** a provider's minimum refresh interval is 1 hour, the access token lifetime is 30 minutes and the account is in use
- **THEN** the token is refreshed 24 minutes after it was issued

### Requirement: Idle keep-alive refresh
For an account with no traffic the server SHALL refresh only to keep the refresh token alive, at an interval equal to the smaller of the provider's minimum interval and 80% of the refresh token's lifetime, with a jitter that makes it uniformly 0 to 10% earlier than that interval and never later.

#### Scenario: Unused account stays signed in
- **WHEN** an account has no traffic for 45 days and its refresh token expires after 30 days without use
- **THEN** keep-alive refreshes have kept it signed in and its status is still active

#### Scenario: Keep-alive interval
- **WHEN** a provider's minimum interval is 1 day and its refresh token lifetime is 30 days
- **THEN** the idle account is refreshed about once a day

#### Scenario: Jitter only earlier
- **WHEN** an idle account's keep-alive interval is 24 days
- **THEN** every gap between its keep-alive refreshes is between 21.6 and 24 days

### Requirement: Single-flight refresh per account
The server SHALL refresh each account through one refresh at a time, holding a blocking Postgres row lock on the account (`SELECT ... FOR UPDATE`) with a 10-second lock timeout. A worker that waited for the lock SHALL re-read the stored token and, if a newer one is already stored, use it instead of refreshing. A refresh job whose lock wait times out SHALL be dropped, leaving the refresh to the holder. Requests never wait for this lock.

#### Scenario: Two workers need a refresh
- **WHEN** two gateway replicas ask keyconnect-api to refresh the same expired Claude token at the same moment and the first refresh takes 2 seconds
- **THEN** exactly one refresh call reaches the provider and the second worker waits for the lock
- **AND** the second worker finds the new token stored and makes no refresh call

#### Scenario: Newer token already stored
- **WHEN** a refresh is about to start and the stored token is newer than the one that expired
- **THEN** no refresh call is made and the stored token is used

#### Scenario: Lock wait times out
- **WHEN** a refresh job waits for an account's refresh lock and the holding refresh is still running after 10 seconds
- **THEN** the waiting job is dropped without a provider call and the holding refresh stores the new token

### Requirement: Rotated tokens survive a crash
The server SHALL write a new token pair to a `pending_refresh` row as soon as the provider returns it and before using it, then replace the old pair atomically. On recovery after a crash it SHALL try the pending pair first.

#### Scenario: Crash after the provider answered
- **WHEN** the server stops after a refresh returned a rotated refresh token but before the account row was updated
- **THEN** on restart the pending pair is tried first and becomes the stored pair when it works
- **AND** the account is not marked "needs login"

### Requirement: Refresh errors are classified
An `invalid_grant`-class error (`invalid_grant`, or a GitHub 401 on the Copilot token exchange) SHALL mark the account "needs login". Every other refresh error, `invalid_client` and `unauthorized_client` included, SHALL be retried with backoff from 30 seconds doubling up to 15 minutes. The account SHALL stay routable while its token is valid and it is not "refresh failing", and MUST NOT be routed to after the token expires until a refresh succeeds. `invalid_client` SHALL also alert the operator.

#### Scenario: Provider outage during refresh
- **WHEN** a refresh gets HTTP 503 while the access token has 1 hour left
- **THEN** the refresh is retried after 30 seconds, then 60 seconds, doubling up to 15 minutes
- **AND** while the retries fail the account keeps serving requests until it enters "refresh failing" 15 minutes 30 seconds after the first failure

#### Scenario: invalid_client is retried
- **WHEN** a refresh is rejected with `invalid_client` after a provider definition change
- **THEN** the account is not marked "needs login", the refresh is retried after 30 seconds and the operator is alerted

#### Scenario: Token expires while refresh keeps failing
- **WHEN** a refresh first fails with a network error at 10:00:00, its retry at 10:00:30 also fails and the access token expires at 10:01:00
- **THEN** no request is routed to the account from 10:01:00 until a refresh succeeds
- **AND** the account shows "refresh failing" from 10:01:00

### Requirement: Refresh failing state
An account SHALL enter the state "refresh failing" at the first of: at least 3 refreshes in a row have failed with a 5xx, 429 or network error and at least 15 minutes have passed since the first of them; or its access token expires while its latest refresh has failed. A "refresh failing" account MUST NOT be routed to and SHALL be labelled "refresh failing". It SHALL leave the state on the next successful refresh.

#### Scenario: Failures over 15 minutes
- **WHEN** an access token has 1 hour left, a refresh first fails with HTTP 503 at 10:00:00 and its retries at 10:00:30, 10:01:30, 10:03:30, 10:07:30 and 10:15:30 also fail
- **THEN** the account is not "refresh failing" after the failures up to 10:07:30
- **AND** it shows "refresh failing" from 10:15:30

#### Scenario: Short blip
- **WHEN** 3 refreshes fail within 90 seconds while the access token has 1 hour left, and the next one succeeds
- **THEN** the account never shows "refresh failing"

#### Scenario: Token expires first
- **WHEN** a refresh first fails with HTTP 503 at 10:00:00, its retries at 10:00:30 and 10:01:30 also fail and the access token expires at 10:02:00
- **THEN** the account shows "refresh failing" from 10:02:00 and is not routed to

#### Scenario: Recovery
- **WHEN** an account in "refresh failing" gets a successful refresh
- **THEN** it returns to active

### Requirement: Fresh token reaches the gateway
After every successful login or refresh the server SHALL write only the changed key and `kc_token_expires` into the account's gateway deployment in one `/model/update` call, so the gateway never refreshes on its own. A failed write SHALL be retried with backoff from 30 seconds to 15 minutes; the account stays routable on the old token until it expires, then shows "refresh failing". Propagation to every replica and the retry of an early 401 are defined in `gateway-runtime`.

#### Scenario: Refresh updates the deployment
- **WHEN** a refresh returns a new Claude access token
- **THEN** only the deployment's key and `kc_token_expires` change, in one `/model/update` call, and its other settings stay the same
- **AND** the old token, refreshed at 80% of its lifetime, stays valid at the provider while the new one reaches every replica

#### Scenario: Deployment write fails
- **WHEN** `/model/update` fails after a refresh while the old access token has 50 minutes left
- **THEN** the write is retried after 30 seconds, then 60 seconds, doubling up to 15 minutes
- **AND** the account serves with the old token and shows "refresh failing" once that token expires without a successful write

### Requirement: Sign in again only on a revoked grant
An account SHALL be marked "needs login" only when a refresh is rejected with an `invalid_grant`-class error. A provider 401 SHALL trigger one refresh (see `gateway-runtime`), at most one per account per 60 seconds; a provider 403 SHALL NOT trigger a refresh and SHALL be returned as a provider refusal. A "needs login" account MUST NOT be routed to; it SHALL show "Sign in again" to the owner and "{owner} needs to sign in again" to the group, and asks for it SHALL be disabled.

#### Scenario: Refresh token revoked
- **WHEN** the provider rejects the refresh token of Kenji's Claude Pro account with `invalid_grant`
- **THEN** no request is routed to that account
- **AND** Kenji's account row shows the badge "Sign in again"
- **AND** other members see "Kenji needs to sign in again" and the "Ask Kenji" button is disabled

#### Scenario: 401 fixed by a refresh
- **WHEN** a request gets a provider 401 and the following refresh succeeds
- **THEN** the account stays active and later requests use the new token (the retry of the failed request is defined in `gateway-runtime`)

#### Scenario: Second 401 within 60 seconds
- **WHEN** a provider 401 triggered a refresh of an account at 10:00:00 and another request on it gets a 401 at 10:00:40
- **THEN** no second refresh starts before 10:01:00 and the 401 is returned to the client

#### Scenario: 403 is not refreshed
- **WHEN** a provider answers a request with HTTP 403
- **THEN** no refresh starts, the account stays active and the client receives the 403

#### Scenario: Signing in again restores the account
- **WHEN** the owner completes a new login with the same provider account id for an account marked "needs login"
- **THEN** the account returns to active with its sharing settings and gifts unchanged

### Requirement: Login expiry notification ladder
The system SHALL notify the owner on three independent triggers: "refresh failing" when the account enters that state, "expiring soon" when a known refresh-token expiry is within 48 hours, and "needs login" on an `invalid_grant` rejection. Each SHALL be a desktop notification with one-click sign-in, sent only when "A login is about to expire" is on, and delivered per `desktop-client`. "Expiring soon" SHALL be checked hourly and sent once per known expiry; a new expiry value re-arms it.

#### Scenario: Refresh keeps failing
- **WHEN** an account enters "refresh failing" at 10:15:30 after refreshes failing since 10:00:00
- **THEN** the owner gets a "refresh failing" notification with a sign-in action

#### Scenario: Triggers are independent
- **WHEN** an account's refresh token is known to expire in 40 hours and its refreshes have not failed
- **THEN** the owner gets "expiring soon" without a "refresh failing" notification first

#### Scenario: Expiring soon
- **WHEN** an account's refresh token is known to expire in 47 hours
- **THEN** the owner gets an "expiring soon" notification with a sign-in action

#### Scenario: Expiring soon sent once
- **WHEN** an account's refresh token expiry stays known and inside 48 hours for 30 hourly checks
- **THEN** the owner gets exactly one "expiring soon" notification
- **AND** after a re-login sets a new expiry that later comes within 48 hours, one more is sent

#### Scenario: Notification turned off
- **WHEN** the owner turned off "A login is about to expire"
- **THEN** no expiry notification is shown, and the account row still shows "Sign in again" once it needs login

### Requirement: Own accounts follow a group change
When the owner moves to another home group, their own accounts SHALL move with them to the new group (as part of the group change defined in `identity`) and MUST NOT serve members of the old group afterwards. When the owner's group is deleted, or the owner loses their home group, their accounts SHALL be paused and the owner notified; they SHALL resume when the owner has a home group again.

#### Scenario: Ana moves group
- **WHEN** Ana, owner of "Claude Pro", moves from group "platform" to group "data"
- **THEN** "Claude Pro" belongs to group "data"
- **AND** no request from a "platform" member is served by it

#### Scenario: Group deleted
- **WHEN** a realm admin deletes group "platform" while Ana owns "Claude Pro" in it
- **THEN** "Claude Pro" is paused and no request is routed to it
- **AND** Ana is notified

#### Scenario: Added to a second group
- **WHEN** Ana, owner of "Claude Pro" in group "platform", is added to group "data" as an ask-only member
- **THEN** "Claude Pro" stays active in "platform" and serves no "data" member except through a gift

#### Scenario: Back in one group
- **WHEN** Ana, whose home group was removed, gets home group "platform" again
- **THEN** "Claude Pro" resumes in group "platform" with its sharing settings unchanged

### Requirement: Accounts that are not active
An account that needs login, is disabled by an admin or was removed by an admin MUST NOT be routed to. Queue items for it SHALL be skipped and new asks for it rejected (see `share-requests`). Gifts on an account that needs login or is disabled SHALL pause and resume when it is active again; gifts on a removed account SHALL end, and a reconnect starts with no gifts. Pauses KeyConnect makes itself SHALL be tagged `kc_paused_by: keyconnect` and are never an admin disable (see `litellm-admin`).

#### Scenario: Admin disables an account
- **WHEN** an admin disables Ana's "Claude Pro", on which Tomás has a 10% gift
- **THEN** no request is routed to it and Tomás's queue skips the gift
- **AND** a new ask for "Claude Pro" is rejected

#### Scenario: Gift resumes
- **WHEN** Kenji's account needed login, Ben's 15% gift on it was paused, and Kenji signs in again
- **THEN** Ben's gift is served again with its 15% unchanged

#### Scenario: Removed by an admin
- **WHEN** an admin removes Ana's "Claude Pro", on which Tomás has a 10% gift, and Ana reconnects the same provider account
- **THEN** Tomás's gift ended at the removal and the reconnected account has no gifts

#### Scenario: KeyConnect's own pause
- **WHEN** KeyConnect pauses Ana's "Claude Pro" because her group was deleted
- **THEN** the account carries `kc_status: paused` with `kc_paused_by: keyconnect` and is not shown as "Paused by an admin"

### Requirement: Accounts of a disabled owner
When the owner is suspended in KeyConnect, the owner's accounts SHALL pause and MUST NOT be routed to, and gifts given from them SHALL end. Keep-alive refresh SHALL continue for as long as the suspension lasts, so the provider login stays alive. When the user is restored, the accounts SHALL resume without a new provider sign-in.

#### Scenario: Owner disabled
- **WHEN** a realm admin suspends Ana while her "Claude Pro" gives Tomás 10%
- **THEN** "Claude Pro" is paused, no request is routed to it and Tomás's gift ends
- **AND** keep-alive refreshes keep its login alive

#### Scenario: Disabled for longer than 30 days
- **WHEN** Ana has been suspended for 31 days and "Claude Pro" reaches its keep-alive time
- **THEN** the keep-alive refresh runs

#### Scenario: Owner enabled again
- **WHEN** a realm admin restores Ana 45 days after suspending her
- **THEN** "Claude Pro" is active again and can be routed to, without a new sign-in

### Requirement: Disconnect an account
The owner SHALL be able to disconnect an account. Disconnecting SHALL make it unroutable, end every gift given from it, remove it from every queue and close open asks for it at once, then delete its gateway deployment in LiteLLM and then KeyConnect's stored credentials. A failed `/model/delete` SHALL be retried with backoff from 30 seconds to 15 minutes until it succeeds.

#### Scenario: Owner disconnects
- **WHEN** Ben disconnects "Claude Max 20x", which gives Tomás 15%
- **THEN** no further request is routed to that account
- **AND** Tomás's gift from it ends and leaves his queue
- **AND** the stored tokens are deleted

#### Scenario: Deployment deleted first
- **WHEN** Ben disconnects "Claude Max 20x" and the LiteLLM `/model/delete` call fails
- **THEN** KeyConnect keeps its stored tokens, the account stays listed and the delete is retried after 30 seconds, doubling up to 15 minutes
- **AND** no request is routed to the account and its gifts have ended

#### Scenario: Open ask closes
- **WHEN** Priya has an open ask for "Claude Max 20x" and Ben disconnects it
- **THEN** Priya's ask is closed and can no longer be answered

### Requirement: No automatic disconnect
Only the owner, a group admin (for a group account) or a realm admin SHALL disconnect an account. No job, reconcile, migration, membership change or missing LiteLLM deployment SHALL disconnect an account, delete its stored credentials or make it need a new provider sign-in; such an event SHALL pause the account (naming who or what paused it) and keep its login alive.

#### Scenario: Deployment missing in LiteLLM
- **WHEN** reconcile finds Ana's "Claude Pro" deployment missing after KeyConnect's last successful write to it
- **THEN** the deployment is recreated, "Claude Pro" shows "Paused by an admin", its stored tokens are kept and refreshed, and Ana is not asked to sign in or reconnect

#### Scenario: Owner leaves the group
- **WHEN** Ana leaves her home group
- **THEN** her accounts are paused by KeyConnect, keep their stored tokens and are refreshed

#### Scenario: Migrations keep accounts
- **WHEN** the database is upgraded through every migration
- **THEN** no account row or stored credential is deleted and no account status changes

### Requirement: Long refresh failure never asks to sign in
A refresh that keeps failing with anything other than `invalid_grant` SHALL keep the account in "refresh failing" and retry with backoff (30 seconds doubling to 15 minutes) for as long as it fails; it MUST NOT turn into "needs login", however long it lasts or after the access token expired.

#### Scenario: Provider down for three days
- **WHEN** every refresh of Ben's account fails with HTTP 503 for 3 days
- **THEN** the account stays "refresh failing", is not routed to, is retried at least every 15 minutes, and Ben is not asked to sign in
- **AND** the first successful refresh makes it active again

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
