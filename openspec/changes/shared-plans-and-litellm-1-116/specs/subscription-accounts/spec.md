## MODIFIED Requirements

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
