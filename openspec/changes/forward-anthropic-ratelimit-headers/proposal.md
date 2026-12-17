## Why

pi shows Claude's 5-hour and weekly usage from Anthropic's `anthropic-ratelimit-unified-*` response headers. Through
KeyConnect these headers are dropped (found in the fix-claude-prompt-caching spike), so users see no usage and cannot
tell when a window is draining.

## What Changes

- KeyConnect passes Anthropic's `anthropic-ratelimit-unified-*` response headers of the account that served the
  request back to the client, on streamed and non-streamed answers, in every dialect.
- Only on requests served by a subscription account the user may see (their own or one shared in their group); the
  values describe that account's window, which is what pi shows.

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `gateway-runtime`: new requirement "Anthropic usage headers reach the client".

## Impact

- `server/plugin` response hook (LiteLLM `additional_headers` / response headers), tests L1 wire and L2 conformance.
- Docs: members docs note that pi shows the 5-hour window of the account in use.
