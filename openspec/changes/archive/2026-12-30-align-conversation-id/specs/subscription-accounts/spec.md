## RENAMED Requirements

- FROM: `### Requirement: Credential checked with one call`
- TO: `### Requirement: Credential checked before an account is created`

## MODIFIED Requirements

### Requirement: Credential checked before an account is created
Before an API-key account is created keyconnect-api SHALL check the credential with a LiteLLM `/health/test_connection` call (max 16 output tokens) on the cheapest catalog chat model of the provider or the SageMaker endpoint. An authentication error or missing credit (402) SHALL end the check. After any other refusal up to 3 more chat models, spread over the price range, SHALL be asked, within 60 seconds in all, before the credential counts as refused. Each call SHALL carry a fresh `litellm_session_id`, which is not stored with the account. An authentication, permission, bad request or unreachable answer refuses: "This doesn't look like a key for this provider." for one key, else "These details were not accepted by <provider>.". A rate limit, timeout or 5xx as the first answer connects. No catalog model: no check, but an entered base URL SHALL answer `<base URL>/models`: a 401 or 403 refuses as above, and an address that answers without a model list (404, 405, a web page) refuses with "No model list at this address. Check the API base.". An empty list, a timeout or a 5xx connects. When neither call gives a verdict and nothing accepts a connection at the entered base URL, the connect SHALL be refused with "Nobody answers at this address. Check the API base."; for a provider of `seed.yaml` it is tried again, after the others. LiteLLM not answering SHALL be a 503 "Try again", nothing created.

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
