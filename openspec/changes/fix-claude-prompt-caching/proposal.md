## Why

Teams on KeyConnect 0.4.0 drained every Claude Pro/Max 5-hour window within minutes. A spike with one
Claude login (pi 1.10 in a container, KeyConnect 0.4.0 test stack, same 4-turn conversation with ~16k tokens of context,
`claude-haiku-4-5`) measured:

| per conversation | pi -> Anthropic | pi -> KeyConnect 0.4.0 -> Anthropic |
|---|---|---|
| requests | 4 | 4 |
| uncached input tokens | 40 | 62,951 |
| cache read | 47,883 | 0 |
| cache write | 15,996 | 0 |

From turn 2 every request through KeyConnect costs the full context (~15.7k) instead of ~1.6k: about 10x the 5-hour
quota per turn, more as a coding session grows. Cause: pi sends Claude through KeyConnect over the Responses API with
`prompt_cache_key` only (an OpenAI field); LiteLLM's Anthropic transform adds no `cache_control`, and Claude Code compat
is specified to add none ("MUST NOT add a prompt-cache breakpoint"). Anthropic caches nothing. LiteLLM's deployment
option `cache_control_injection_points` did not help on this path (measured: still 0 cached tokens).

Second finding: KeyConnect does not pass Anthropic's `anthropic-ratelimit-unified-*` headers back to the client, so pi
cannot show the 5-hour usage. Kept out of this fix (separate change).

## What Changes

- **Prompt caching on every request KeyConnect routes to Anthropic's own API** (Claude subscriptions and Anthropic API
  keys on `api.anthropic.com`; Z.ai and other Anthropic-compatible hosts, Bedrock and Vertex are left alone): when the
  client sent no `cache_control` of its own, KeyConnect sets Anthropic's top-level automatic cache breakpoint
  (`cache_control: {"type": "ephemeral"}`), which caches the whole prefix up to the last cacheable block and moves with
  the conversation. A request that already carries breakpoints (pi's Anthropic provider, Claude Code) is left as it is,
  so the 4-breakpoint limit is never exceeded.
- **Spec fix:** "Claude Code compat skips Claude Code" drops "MUST NOT add a prompt-cache breakpoint"; a new
  requirement "Prompt caching on Anthropic requests" says when the breakpoint is added.
- **Acceptance:** the spike's 4-turn conversation through KeyConnect reads the cache from turn 2 (cache read > 0, weighted input
  at most 1.5x direct pi).
- **Off switch:** `KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off` in the LiteLLM environment, should an Anthropic change ever
  refuse the field.
- **Release:** ships in the next release, together with the other open changes, with a CHANGELOG note telling operators the drain is fixed.

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `gateway-runtime`: "Claude Code compat skips Claude Code" (no ban on breakpoints) and new "Prompt caching on Anthropic
  requests".

## Impact

- `server/plugin/src/keyconnect_plugin/compat/` (cache breakpoint applied in the deployment pre-call hook with compat),
  `hooks.py`.
- Tests: plugin L1 wire test on the in-process fake (top-level `cache_control` reaches `/v1/messages` in every dialect,
  not added when the client set its own, not added for non-Anthropic deployments); live spike re-run as acceptance.
- Docs: `docs/deploy.md` "Prompt caching on Claude accounts"; release note through the commit message.
- Known limit: a conversation moved to another account (cooldown, gift ends) pays one cache write there; KeyConnect pins
  conversations to one account, so this is rare.

## Discipline Skills

`systematic-debugging`, `performance-optimization`, `doubt-driven-review`
