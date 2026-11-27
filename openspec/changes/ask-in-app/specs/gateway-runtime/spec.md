# Spec Delta

## MODIFIED Requirements

### Requirement: Model-conditional queue errors
The strategy SHALL use the first queue item that can serve the requested model and has room. The accounts that can serve are those of the caller's home group and the accounts behind gifts the caller received (ask-only groups). If none serves the model, it SHALL return HTTP 404 `keyconnect_model_not_available`. If accounts exist but none has room, it SHALL return HTTP 429 with type `keyconnect_no_room` and `Retry-After` set to the earliest reset, in the error format of the request's dialect.

#### Scenario: Model not served in the group
- **WHEN** a caller requests `gemini/gemini-2.5-pro` and no account in the caller's group serves it, and no gift the caller received does
- **THEN** the response is HTTP 404 with error code `keyconnect_model_not_available`

#### Scenario: No room
- **WHEN** every account serving the model is closed for the caller and the earliest reset is in 1200 seconds
- **THEN** the response is HTTP 429 with type `keyconnect_no_room` and `Retry-After: 1200`
- **AND** the body is a valid error for Responses, Chat Completions or Messages, matching the request's endpoint

#### Scenario: Served by a gift from another group
- **WHEN** Ana's home group has no account serving `gpt-5` and her queue holds a gift on Kenji's "GPT Team" from her ask-only group "design"
- **THEN** the request is routed to "GPT Team" within the gift
