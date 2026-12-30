## ADDED Requirements

### Requirement: Every request names its pi session
The package SHALL send pi's session id as the header `session-id` on every model request, in both dialects and whatever cache setting pi uses. Without a session id it SHALL send no such header.

#### Scenario: Chat Completions model
- **WHEN** pi with session "0199-abc" asks a model whose recommended API is Chat Completions
- **THEN** the request carries `session-id` "0199-abc"

#### Scenario: Two sessions with the same first message
- **WHEN** two pi sessions both start with "hi" on an OpenCode Go model
- **THEN** OpenCode receives two different `x-opencode-session` values
