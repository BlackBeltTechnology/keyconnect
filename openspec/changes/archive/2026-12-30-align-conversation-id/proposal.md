# One conversation id for KeyConnect and LiteLLM

## Why

KeyConnect and LiteLLM each work out which conversation a request belongs to, and never tell each other.

- LiteLLM (`litellm_session_id`) reads session headers and hands the id to the providers that want one: OpenCode's
  `x-opencode-session`, Fireworks' `x-session-affinity`, ChatGPT's `session_id`.
- The KeyConnect plugin (`convkey.py`) reads `prompt_cache_key`, other headers or the first message, and uses the id to
  keep a conversation on one account. It never sets `litellm_session_id`.

pi sends its id as `session-id` and `prompt_cache_key`. LiteLLM accepts `session-id` only from Codex, so for pi it sees
no conversation. Result in 0.5.0: every OpenCode Go request from pi is refused
("MissingSessionID"), and the account cannot be connected at all, because the credential check sends no id either.
Before this, the same gap was closed for one provider at a time (`prompt_cache._session`), so the next provider broke.

## What Changes

- **One id.** At the start of every request the plugin settles the conversation id once and sets it as LiteLLM's
  `litellm_session_id`. KeyConnect pins by the same id. LiteLLM hands it to the providers; KeyConnect keeps no list of
  providers or of provider headers.
- **The id is KeyConnect's own**, a UUID derived from the caller's API key and the conversation. What a client sends as an
  id does not leave the server through this path, and two people on one shared account never share a session.
- **The Gemini Code Assist special case goes:** our handler reads `litellm_session_id` like any LiteLLM provider.
- **Our pi package sends pi's session id** with every request. Today pi sends none over Chat Completions.
- **The credential check sends an id**, so providers that require one can be connected.
- **Every provider is checked, not a sample.** A sweep sends a request to every provider people can connect, through the
  real LiteLLM image without network, and compares what would go out with and without the id. It becomes a release gate.

Not in this change: Anthropic's cache breakpoint (a marker in the body, not an id), and the bugs listed in design.md
"Found on the way".

## Capabilities

### Modified Capabilities

- `gateway-runtime`: "Conversation key" and "Prompt caching on every provider"; new "LiteLLM gets the conversation id"
  and "Every offered provider is swept before a release".
- `pi-provider-package`: new "Every request names its pi session".
- `subscription-accounts`: "Credential checked with one call" carries a session id.

## Discipline Skills

- `doubt-driven-review`: done on this plan (design.md "Review"); again if task 1 changes a decision.
- `security-hardening`: a client-supplied value decides an upstream header.
- `code-simplification`: after task 2, one resolver must remain.

## Impact

- `server/plugin`: `convkey.py`, `hooks.py`, `compat/prompt_cache.py`, `gemini_code_assist.py`.
- `server/api`: `accounts/keycheck.py`. `client/pi-provider`: `stream.ts` (needs a package release).
- Tests: plugin unit and wire tests, `tests/integration/fake_provider`, `tests/conformance` (sweep).
- On upgrade pins stay valid for pi, Codex and Claude Code. ChatGPT, Fireworks and Gemini see a new session id once, so a
  running conversation may rebuild its cache once.
- LiteLLM's spend log records the id as `session_id`; prompts stay out of it as before.

Docs: `docs/architecture.md`, `docs/deploy.md`
