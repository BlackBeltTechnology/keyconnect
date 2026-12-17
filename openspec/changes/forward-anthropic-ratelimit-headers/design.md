## Context

LiteLLM exposes upstream response headers to hooks (`_hidden_params["additional_headers"]`, prefixed
`llm_provider-`). KeyConnect's plugin post-call hook can set response headers.

## Decisions

- Copy only `anthropic-ratelimit-unified-*` (allowlist), from the upstream answer of the account that served it.
- Streamed: headers are sent before the first chunk; the upstream headers are known at that point.

## Risks

- Header names change upstream: the allowlist is a prefix.
