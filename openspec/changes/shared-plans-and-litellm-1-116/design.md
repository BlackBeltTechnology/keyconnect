# Design

## Context

Facts, from the code and from a trial of LiteLLM 1.116.0 (`spike/litellm-1.116.patch`, full stack, 823 tests):

- `usage_unknown` (`server/plugin/src/keyconnect_plugin/quota.py:254`) closes a percent plan without windows to everyone
  but the owner. `zai_glm`, `kimi` and `gemini` are `subscription_window` with no `quota` block
  (`server/api/src/keyconnect_api/accounts/providers/`).
- A plan shared with all groups has `sharing_enabled = false` (`accounts/logins.py:671`), so `_pollable`
  (`accounts/quota.py`) does not count it as waited for.
- `main-stable` is 1.116.0, digest `sha256:3da50b8a...c041c31`.
- 1.116.0 runs as uid 65532. Our image build and `model-map-init` (volume owned by root) fail; both work with the patch.
- 1.116.0's image already holds meteorjson 3.13.0, which `ops/litellm/meteorjson.txt` adds today.
- The router is rewritten in Rust. `set_custom_routing_strategy` stays; the attribute our install check reads
  (`hooks.py:228`) is gone, so every request is refused with 503. The strategy is now `router._core._custom_strategy`.
- With that check adapted, 13 tests fail. Expected changes: replica start, map-init as another user, router state
  names, moved service names, and a follow-up LiteLLM now refuses instead of losing its history. The rest: D7 to D9 and
  the sweep, which no longer sees Claude's Messages requests.

## Decisions

- **D1 Read the usage instead of loosening the gate.** Each has an endpoint that takes the account's own credential:

  | Provider | Request | Reading |
  |---|---|---|
  | Z.ai | `GET https://api.z.ai/api/monitor/usage/quota/limit`, `Authorization: <key>` without Bearer | `data.limits[]` of type `TOKENS_LIMIT`: unit 3 = hours, 6 = weeks; `percentage`, `nextResetTime` (ms, optional) |
  | Kimi | `GET https://api.kimi.com/coding/v1/usages`, Bearer | `limits[]` (`window`, `detail.limit/used/remaining/resetTime`), `usage` (7 days), `usages.limit_5h/limit_week/limit_month_total` (`used_ratio`, `reset_time`). Same window twice: the higher one |
  | Gemini | `POST https://cloudcode-pa.googleapis.com/v1internal:retrieveUserQuota` `{project}`, Bearer | `buckets[]` per model: `remainingFraction`, `resetTime`. One `1d` window: the fullest bucket |

  Z.ai's `TIME_LIMIT` (tool calls) is ignored: it does not limit chat. A window without a reset time gets now plus its
  length. Sources: Z.ai's ZCode docs, the Kimi and Gemini command line tools. Kimi and Gemini are built from those and
  recorded bodies, not from a live account; the release notes say so.
  Rejected: serving owner-less accounts with unknown usage. It would switch off the per-group caps an admin set.
- **D2 First reading at connect.** After an account with a usage endpoint is created, one reading is taken in the same
  request, at most 10 s; a failure does not undo the connect. `_pollable` treats `shared_all` like shared.
- **D3 Two Z.ai entries.** The generated `zai` provider is skipped today because the hand-written plan claims it
  (`generated.py` `_taken`). Only pay-per-token definitions claim a provider from now on, so `zai` appears by itself, with
  LiteLLM's own route and prices. The plan entry asks the usage endpoint at connect: `success: false` with an answer
  means the key has no plan and is refused with "This key has no GLM Coding Plan. Connect it as Z.ai API instead.";
  no answer connects. Accounts already connected keep working for their owner; the release notes tell people with a
  pay-per-use key to connect it again.
- **D4 No credit.** 402, or an error text that says so (`insufficient`, `credit`, `balance`, `billing`, `quota` with a
  4xx), refuses the connect with "<provider> accepted the key but says it has no credit left. Add credit there and try
  again.". The provider's text is not shown: it may echo the request.
- **D5 The provider's own error.** When no account is left and this request got at least one provider failure, the client
  gets the last one (status, type, scrubbed message, Retry-After of the earliest cooldown) instead of
  `keyconnect_no_room`. A request that reached no provider keeps `keyconnect_no_room`. The existing order stays: a 401
  first, then a refusal of the model.
- **D6 Install check.** `installed()` is `router._core._custom_strategy is self.strategy`, checked again right after
  installing. Still 503 when it is not ours. The touchpoint test reads the instance, not the class.
- **D7 Thinking guard.** Accept any further arguments, and use LiteLLM's wider `is_anthropic_thinking_strip_error`; also
  answer False for the new "must open with thinking" retry. No resend without thinking, as before.
- **D8 Two thinking blocks before a text.** 1.116.0 drops both when such an answer is replayed over Responses; 1.109.1 did
  not. LiteLLM did this on purpose (its pull request 55327): Claude refuses blocks side by side after a hidden tool
  step. First find which rule drops them and whether a real answer has this form. A real form must survive: fixed in
  our pre-call through a public hook or LiteLLM setting, else the release waits. A form no provider writes is recorded
  in the test with the reason, never silently removed.
- **D9 New LiteLLM surface.** Each of the 89 new write routes gets a class in `litellm-write-routes.json`; anything that
  could write what KeyConnect owns is refused. The new workspaces (customer portal, conversations, lens) stay as
  LiteLLM ships them if they need no KeyConnect data, else they are switched off by LiteLLM's setting.
- **D10 Non-root.** The image builds as root and ends as `nonroot`. `model-map-init` gets `user: "0:0"`: it writes
  into the existing root-owned volume and LiteLLM never mounts it for writing. Works for installed servers and for
  going back to 0.5.1.
- **D11 LiteLLM updates by hand.** Preparing a release sets the newest `main-stable` digest and the same version in
  `server/plugin/pyproject.toml`; a test already fails when they differ. Renovate's file goes.
- **D12 Not offered:** fal_ai, gdc, gradient_ai, microsoft_365_copilot, predibase, sagemaker, sagemaker_nova,
  vertex_ai_beta, vllm (its server form `hosted_vllm` stays). `SKIP` in `generated.py`, each with its reason. The sweep
  fails when a provider that sends nothing in any form is still offered. Final list from the sweep on 1.116.0.

## Risks

- LiteLLM's database migration from 1.109.1 to 1.116.0 may not be readable by the old version. The upgrade and rollback
  tests decide whether 0.5.2 raises the minimum rollback version.
- An endpoint may change without notice. Then the plan is closed to others again, as today, and a warning is logged.
- `Router._core` stays private. The per-request check fails closed.

## Seams under test

keyconnect-api routes, `/v1` over the full stack with the fake provider, the built LiteLLM image, `deploy.sh`.
