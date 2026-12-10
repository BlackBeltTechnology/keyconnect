# Spec Delta

## MODIFIED Requirements

### Requirement: One endpoint, openai-responses for every model
Every model SHALL be usable through the `openai-responses` dialect at `https://<server>/v1` with the user's API key, unless its family is listed on the API access page as "use chat completions for <family>". A family that fails the `openai-responses` conformance run SHALL be listed that way until it passes. This is the registration the API access page shows and recommends for Codex, the OpenAI SDK and pi's manual `models.json` block; the KeyConnect pi package follows the same rule per model through the recommended API in `/v1/models`, for models served by the providers a listed family's run uses; a listing does not cover models served through other providers (for example aggregators), which no conformance run measures, and those use `openai-responses`.

#### Scenario: Same registration for every family
- **WHEN** pi is registered with `"api": "openai-responses"` and base URL `https://<server>/v1` and no family is listed
- **THEN** Claude, OpenAI, Gemini, DeepSeek and Kimi models all answer through that one provider entry

#### Scenario: Family fails the openai-responses run
- **WHEN** the Kimi family fails the `openai-responses` conformance run
- **THEN** the API access page lists "use chat completions for Kimi" until a later run passes

## ADDED Requirements

### Requirement: The pi package is part of the conformance suite
The suite SHALL drive the KeyConnect pi package through the stack from the package's own test harness on its pinned pi: a stack leg (every family, plus a family listed through a test list, over chat completions) on every pull request and in the release gate, and a live Claude leg wherever the suite runs live, where Claude's thinking signatures arrive byte-identical across a multi-turn tool conversation.

#### Scenario: Claude through the package
- **WHEN** the suite runs a Claude thinking plus tool conversation through the package
- **THEN** Claude accepts every turn and the signatures it receives are byte-identical to those it produced

#### Scenario: Listed family through the package
- **WHEN** a family is listed for chat completions and the suite sends one of its models through the package
- **THEN** the request reaches `/v1/chat/completions` and answers
