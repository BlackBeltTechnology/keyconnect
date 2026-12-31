# Shared plans answer, on LiteLLM 1.116.0

## Why

- **A Z.ai, Kimi or Gemini plan shared with a group or with all groups never answers.** KeyConnect lets others use a
  plan only while it knows the plan's usage, and it has no usage reading for these three. Our `quota` spec asks
  for a reading or a plan type that needs none.
- **LiteLLM is seven weeks old** (1.109.1; stable is 1.116.0). Newer models are missing, and a follow-up that only
  names the previous answer silently loses the conversation on providers without a Responses API. The Renovate pull
  requests the specs promise never came: nothing runs Renovate.
- **Wrong messages.** A key without credit gets "This doesn't look like a key". An overloaded provider gets "No account
  with room".
- **Eight offered providers can't answer a chat request at all**, whatever is entered.

## What Changes

- Usage is read for Z.ai, Kimi and Gemini, right after connecting and then every 15 minutes. A plan shared with all
  groups counts as waited for.
- Z.ai becomes two entries: "Z.ai GLM Coding Plan" (as today) and "Z.ai API" (pay per use, weekly budget). A
  pay-per-use key in the plan entry is refused with a pointer to the other one.
- LiteLLM 1.116.0: non-root image, our own orjson replacement removed (LiteLLM ships it), the routing install check and
  the thinking guard follow LiteLLM's new router; a guard for thinking LiteLLM now drops, new admin routes and workspaces classified.
- LiteLLM is updated by hand, as part of preparing a release. Renovate's file and its promises in specs and docs go.
- Clear messages for a key without credit, and the provider's own error when every account tried in a request failed.
- The eight unusable providers are no longer offered; Heroku's address becomes required.

Not in this change: servers updating LiteLLM by themselves, SageMaker or Vertex (beta) forms, Claude-format models of
OpenCode Go beyond what LiteLLM 1.116.0 brings.

Mockup: skipped - no new screen; one more provider row, one hidden set, changed messages in existing places.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `quota`: usage readings of Z.ai, Kimi and Gemini; first reading at connect; plans shared with all groups waited for.
- `subscription-accounts`: two Z.ai entries, no-credit message, providers not offered.
- `gateway-runtime`: provider's own error when every tried account failed; unknown earlier turns refused; LiteLLM update.
- `edge-route-contract`: one read of LiteLLM's admin UI needs no session.
- `release-deployment`, `litellm-admin`, `protocol-conformance`: LiteLLM updates by hand at a release; non-root image.

## Impact

`server/api` (accounts: quota, oauth, definitions, generated, keycheck, logins), `server/plugin` (hooks, failure,
thinking_guard), `ops/litellm`, the `model-map-init` module of every deployment example, `uv.lock`, `.github`, docs.
Operators upgrade as usual; LiteLLM migrates its own database on first start.

## Discipline Skills

- `doubt-driven-review`: the design, before it stands (router internals, upgrade of installed servers).
- `systematic-debugging`: thinking lost with two blocks before a text.
- `security-hardening`: new LiteLLM write routes; the usage request carries a user's key.
- `observability-instrumentation`: usage readings that fail.
