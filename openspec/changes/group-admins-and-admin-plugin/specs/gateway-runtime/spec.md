# Spec Delta

## ADDED Requirements

### Requirement: Admin timeouts applied per request
The gateway's pre-call hook SHALL drop a client-sent `timeout`, `stream_timeout` or `request_timeout` and set the
request's timeouts from the model's connection settings in redis-kc `kc:cfg:model_settings` (re-read at most every
`COMPAT_TTL_S`; a dated snapshot takes its alias's). Without model settings the route's deployment values, then
`router_settings`, apply. The stream total cap stays. redis-kc down or a bad value SHALL keep the last settings.

#### Scenario: Model setting wins over the route
- **WHEN** `openai/o3-pro` has a first-byte timeout of 300 s and its OpenAI API route 120 s
- **THEN** a streamed `o3-pro` request is sent with `stream_timeout` 300

#### Scenario: Client timeout dropped
- **WHEN** a client sends `"timeout": 5000` in a request body for a model without settings
- **THEN** the request reaches LiteLLM without the client's timeout and the gateway's 600 s applies

#### Scenario: Dated version inherits
- **WHEN** `anthropic/claude-haiku-4-5` has a whole-answer timeout of 120 s and a client calls
  `anthropic/claude-haiku-4-5-20251001`
- **THEN** that request is sent with `timeout` 120
