# Design

## Context

Facts, from the code and from a trial of LiteLLM 1.116.0 (full stack, 823 tests):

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

  Z.ai's `TIME_LIMIT` (tool calls) is ignored: it does not limit chat. Gemini's project comes from `loadCodeAssist`, as in
  the plugin; without a project there is no reading. Sources: Z.ai's ZCode docs, the Kimi and Gemini command line tools.
  Kimi and Gemini are built from those and recorded bodies, not from a live account; the release notes say so.
  Rejected: serving owner-less accounts with unknown usage. It would switch off the per-group caps an admin set.
- **D1a Readings decide what each group used.** These three send no quota headers. Between two readings a finished request
  counts by estimate: its weighted tokens over the last tokens-per-percent, 0.5% before one is known, and the estimate
  also raises the window's used percent, so the owner's limit sees it at once. The weighted tokens are kept per lane.
  The next reading replaces the estimates: the measured increase is divided among the lanes by their share of the
  tokens, and gives the new tokens-per-percent. Use outside KeyConnect is charged to the lanes, so limits get stricter.
  A reading below half of the last reading (not of an estimate), or any drop once the known reset time has passed, is a
  reset: every lane starts at 0 and the whole new percent is divided. A smaller drop is the provider correcting itself.
  Accounts with quota headers keep today's rule.
  Details: requests settled after the provider was asked are not in its answer, so they keep their estimate until the
  next reading. Z.ai counts in whole percents: tokens of a reading without an increase wait for the next one. A rate no
  request used between two readings is forgotten (back to 0.5%): a tiny request next to use outside KeyConnect measures
  a rate that closes the plan to everybody, and without a request it would never be measured again.
- **D1b Moving reset times.** Lane usage is stored under the window's reset time (`ledger/keys.py:231`). The stored reset
  stays while it lies ahead and nothing dropped. When it passes without a drop, the new reset takes over and lane usage
  is carried along, so a cap never starts anew in mid-window.
- **D1c Windows that disappear.** A parser returns the windows it read and those it saw but could not read. A window is
  removed only when a reading without unreadable rows no longer lists it.
- **D2 First reading at connect, and with a valid token.** After the connect is committed, in both connect paths, one
  reading runs outside every lock and transaction through `_claim` (so the runner does not repeat it), at most 10 s; a failure does not undo the connect.
  `_pollable` and `usage_flips` treat `shared_all` like shared, and no snapshot as unknown. An expired token is refreshed
  before the reading, and a refresh on an account with unknown usage is followed by a reading: Kimi and Gemini have no
  keep-alive, so a shared plan would otherwise stay closed after a quiet night.
- **D3 Two Z.ai entries.** The generated provider is skipped today because the hand-written plan claims it (`generated.py`
  `_taken`). A hand-written plan no longer claims. A generated provider whose id or model prefix a hand-written definition
  has gets `_api` (not the family: Kimi's family is `moonshot`, and the stored id `moonshot` must stay), so it
  becomes `zai_api`, "Z.ai API", as Gemini API stands next to Gemini. Its family is `zai_api` too, so a conversation never moves between the two: the plan speaks
  Anthropic's format, the API its own, and thinking would not survive. The plan is renamed "Z.ai GLM Coding Plan".
  The plan entry asks the usage endpoint first. Only an answer that names the missing "coding plan" (Z.ai: code 500 in
  the body) refuses with the pointer; anything else goes on to the normal key check, so a mistyped key keeps its message.
  The same call is the first reading. Connected accounts keep working for their owner. The same key may
  be connected in both entries; the release notes tell people with a pay-per-use key to add it as Z.ai API.
- **D4 No credit.** Ordinary rate limits also speak of quota and billing (Google, Groq), and a busy provider must still
  connect. So: a 402; a 429 only with the code `insufficient_quota` or Z.ai's 1113; another 4xx whose text says
  "credit balance is too low", "insufficient balance", "insufficient funds" or "insufficient credits". Checked before
  the rate-limit rule. The provider's text is not shown: it may echo the request.
  LiteLLM's answer is text only, and its OpenAI client (OpenAI, Z.ai) keeps the provider's message without the code. So
  for a 429 two exact sentences count like the codes: Z.ai's "Insufficient balance or no resource package" and OpenAI's
  "exceeded your current quota" together with its `platform.openai.com` link (Google writes the first half too).
- **D5 The provider's own error.** When no account is left and this request got at least one provider failure, the client
  gets the last one instead of `keyconnect_no_room`: the provider's own error, scrubbed. LiteLLM answers an
  overload (529) as 503 in the OpenAI formats, as their clients expect. Retry-After is today's earliest opening (`decision.refusal.retry_after_s`); an overload without a cooldown
  keeps the provider's own value or has none. Order as today: a 401, then a refusal of the model, then this. The message
  may come from someone else's account: scrubbing learns the account's own key, `gsk_`, `xai-`, Z.ai keys, organisation
  ids and email addresses, and applies to the refusal of a model too. LiteLLM retries once and does not ask the
  strategy again when that fails, and it accepts no replacement error from a callback. So the error is cleaned in place: in
  the hook of every failed deployment call (LiteLLM hands it a copy), in the final failure hook (the one it answers with)
  and in mid-stream. Headers that name an organisation or project go too.
- **D5b An unreachable provider.** 1.116.0 raises a refused or lost connection without `litellm_response_headers`, so
  `classify` took it for LiteLLM's own error: no cooldown and "No account with room". It is told by its text now, and the
  address is taken out of the message. Any other error of an attempt that LiteLLM makes itself is named too, but closes no
  account.
- **D5c A dropped connection.** LiteLLM keeps connections open and reuses them; a provider that closes an idle one just then
  leaves the request without an answer ("Server disconnected"). The same account is asked once more and not closed; a
  second time it is a failure. A failed attempt counts once, though LiteLLM reports translated calls twice.
- **D5a A refusal is final.** 1.116.0 waits out a Retry-After below a minute and asks the strategy again: a client without
  room hung for more than 100 s. What the strategy raises carries `num_retries = 0`, which LiteLLM's retry loop reads.
  It also sleeps out a provider's own short Retry-After (1.109.1 did too). So the loop never sees one: it is taken out of
  the error in the deployment hook and put on the answer at the end, from the account's cooldown.
- **D6 Install check.** `installed()` is `router._core._custom_strategy is self.strategy`, checked again right after
  installing. That is per router object, so the old check of the router's identity goes. Still 503 when it is not ours. The touchpoint test reads the instance, not the class.
- **D7 Thinking guard.** Take and pass on every further argument (`caller_messages` decides other retries), and use
  LiteLLM's wider `is_anthropic_thinking_strip_error`; also answer False for the new "must open with thinking" retry. No
  resend without thinking, as before. 1.116.0 sends Claude's `/v1/messages` from Rust, past every Python guard, and there
  re-sends without thinking by itself. `LITELLM_RUST=false` does not change that: the rule is RUST_REQUIRED
  (`rust_bridge/catalog.py:209`). The guard sets that one rule to PYTHON_ONLY; LiteLLM keeps the Python handler. A test
  fails when an update removes it.
- **D8 Two thinking blocks before a text.** Found and reproduced with LiteLLM alone: `_kept_on_text_answer`
  (`responses/litellm_completion_transformation/transformation.py:2906`) replays no thinking at all for a plain text answer
  with several blocks and no position mark. LiteLLM's own comment says Claude 5.6 writes such a pair (thinking, then
  narration). Turns with tool calls keep everything. 1.117.0rc1 is the same. Blocks with text between them are now kept
  in place, which 1.109.1 did not do.
  Decision: a second guard on `text_split_at_thinking_blocks` in that module: several unmarked blocks on replay count as
  placed, when all after the first are narration or the request has no server-side tool. With one (web search) a hidden
  step may lie between them, and Claude would refuse them side by side; there LiteLLM's rule stays. The module calls the
  function twice: only the replay call, which passes a tuple, is changed. Tried: every form keeps its blocks. The mark itself (`text_offset`) set by us does not help. A test names the
  LiteLLM function, so an update that moves it stops the release.
- **D9 New LiteLLM surface.** Each of the 89 new write routes gets a class in `litellm-write-routes.json`; anything that
  could write what KeyConnect owns is refused. The new workspaces (customer portal, conversations, lens) stay as
  LiteLLM ships them if they need no KeyConnect data, else they are switched off by LiteLLM's setting.
- **D9a The admin UI starts with a request without cookies.** 1.116.0's UI reads `/litellm/.well-known/litellm-ui-config`
  with `credentials: "omit"` and `redirect: "error"`; the gate's redirect left the whole site dead ("Could not determine
  dashboard mode"). The gate lets exactly this GET through. LiteLLM serves it to anyone; it names no version and no data.
  A 404 would do for the UI as well, but nginx turns it into a 500, and installed servers keep their edge.
- **D10 Non-root.** A server keeps its own copy of the setup modules over an upgrade, and those name no user. So the
  image keeps root as its default, as before, and the `litellm` module of the setups sets `user: 65532`. `model-map-init`
  stays root (`0:0`): its volume belongs to root and LiteLLM never mounts it. Installed servers upgrade unchanged; they
  run LiteLLM without root once they take the new modules.
- **D11 LiteLLM updates by hand.** Preparing a release sets the newest `main-stable` digest and the same version in
  `server/plugin/pyproject.toml`; a test already fails when they differ. Renovate's file goes.
- **D12 Not offered:** fal_ai, gdc, microsoft_365_copilot, predibase, sagemaker, sagemaker_nova,
  vertex_ai_beta, vllm (its server form `hosted_vllm` stays). `SKIP` in `generated.py`, each with its reason. The sweep
  fails when a provider that sends nothing in any form is still offered. `sagemaker_chat` works and stays. The
  sweep's `expected.json` decides; this list follows it.

## Risks

- **No rollback below 0.5.2.** 0.5.1 refuses definition fields it does not know (`definitions.py:31`), and LiteLLM migrates
  its database. `.github/rollback-floor` becomes 0.5.2; going back means restoring the backup the upgrade takes, as
  documented for 0.5.0.
- An endpoint may change without notice. Then the plan is closed to others again, as today, and a warning is logged.
- `Router._core` stays private. The per-request check fails closed.

## Seams under test

keyconnect-api routes, `/v1` over the full stack with the fake provider, the built LiteLLM image, `deploy.sh`.

## Review

Code review: @validate (8 findings), @review (12), all taken. Among them: the answered error was not the cleaned copy,
installed servers would not have started (D10), a client's call id could name another group's lane (now refused).

Cycle 2: @validate (11 findings), all taken: D1a to D1c rewritten, rollback floor, server-side tools in D8, scrubbing after
LiteLLM's own retry in D5, the id rule in D3.

Cycle 1: @validate (18 findings) and @propose-review-2 (12). All verified ones taken; D1a to D1c, the family of D3, the
exact codes of D4 and the scrubbing of D5 come from them. D8's first explanation (LiteLLM pull request 55327) was wrong
and is replaced by the traced cause.
