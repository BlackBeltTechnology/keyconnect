# LiteLLM: provider billing / subscription types

Source: `/Users/bmiller/Projects/Pi-Packages/_research/litellm` (same checkout as `litellm.md`, v1.111.0). Paths relative to repo root. Verified in code unless marked (inferred).

## 1. Billing models LiteLLM understands

| Billing model | Example upstreams | How LiteLLM handles it | Where |
|---|---|---|---|
| **Metered, token price** (pay-per-token API key) | OpenAI, Anthropic API, Gemini, Groq, … | Cost per request from the price map. Input/output/cache-read/cache-write/reasoning tokens; **context tiers** (`*_above_128k/200k/256k/272k/512k_tokens`), **cache TTL tiers** (`cache_creation_input_token_cost_above_1hr/12hr`), **service tiers** (`_batches`, `_flex`, `_priority`, `_ultrafast`, `_balanced`) | `model_prices_and_context_window.json`, `litellm/cost_calculator.py` |
| **Metered, other units** | images, audio, video, OCR, search | `*_cost_per_image/pixel/second/character/query/request/page/video`, `code_interpreter_cost_per_session` … | same price map |
| **Provider-reported cost** | OpenRouter, OpenCode Go | Uses the cost the provider states in `usage` instead of the price map | `litellm_core_utils/core_helpers.py::provider_reported_usage_cost` |
| **Prepaid balance / plan credit** | OpenCode Go/Zen (`opencode.ai/zen[/go]`) | `usage.cost` = what hit the prepaid balance (0 inside the plan); `usage.opencode.list_cost` = list price. No balance tracking beyond reading this | `core_helpers.py:1204`, `llms/opencode/` |
| **Flat subscription (monthly fee)** | **only `chatgpt`** (`SUBSCRIPTION_BACKED_PROVIDERS = {"chatgpt"}`, `constants.py:924`) | Operator enters `monthly_fee`, `currency`, `billing_period_start` per `(provider, account_id)`; Usage page shows fee **beside** metered (list-price) spend, per monthly billing period. Account id read from the ChatGPT JWT (`chatgpt_account_id`) | `proxy/management_endpoints/subscription_accounts.py`, `models/subscription_account.py`, `llms/subscription_accounts.py`, `proxy/spend_tracking/subscription_billing_periods.py` |
| **Rate-limit quota (RPM/TPM)** | any | Deployment `rpm`/`tpm`/`itpm` caps for routing; reads upstream `x-ratelimit-remaining-requests/tokens` for metrics | `types/litellm_params.py`, `types/utils.py:4032`, `router_strategy/lowest_tpm_rpm_v2.py` |
| **Budget windows** (our own caps, not the provider's) | any | `max_budget` + `budget_duration` (e.g. `1d`, `30d`) on key / user / team / org (💰) / end-user / **deployment** / **provider** / tag (💰) / model-access-group | `router_strategy/budget_limiter.py`, `types/router.py:639`, `types/proxy/carried_budget_state.py` |
| **"Unlimited" paid / free** | self-hosted vLLM, Ollama, internal plans | No dedicated type. Model it as custom pricing `input_cost_per_token: 0` (or a subscription fee row for `chatgpt` only) | (inferred) |

## 2. Subscription / OAuth account support per provider

| Provider id | Plan it uses | Login | Refresh | Multi-account | Notes |
|---|---|---|---|---|---|
| `chatgpt` | ChatGPT Plus/Pro (Codex backend `chatgpt.com/backend-api/codex`) | Device-code (`auth.openai.com/codex/device`), produces `auth.json` (`CHATGPT_AUTH_FILE`) to mount into the proxy | ✅ (`RefreshAccessTokenError`) | ✅ one deployment per auth file / token | Impersonates `codex_cli_rs` (originator + UA + Codex instructions). The only provider in the subscription-fee report |
| `anthropic` with `sk-ant-oat…` | Claude Pro/Max OAuth token | ❌ no login flow; token supplied as `api_key`, or **the client's own token passed through** (`resolve_used_client_oauth_token`) | ❌ (not found) | via several deployments | Adds the mandatory `oauth` anthropic-beta header (`llms/anthropic/common_utils.py:527-564, 1718`) |
| `github_copilot` | Copilot Individual/Business | Shared device login (`Authenticator`), **per-user OAuth sessions** (each proxy user connects their own Copilot), or GitHub App auth | ✅ token exchange | ✅ | Reads `x-ratelimit-reset` / `retry-after` (`app_auth.py:308,349`). Premium-request multipliers not modelled (not found) |
| `microsoft_365_copilot` | M365 Copilot licence | Per-caller assertion (on-behalf-of) from the request's secret fields | n/a | per user | Enterprise licence per seat |
| `opencode` / `opencode_go` | OpenCode Zen / Go prepaid plan | API key | n/a | ✅ | See prepaid row above |
| `claude_code`, `codex`, `pi`, `opencode` **harness** | — | — | — | — | **Not upstreams.** Runs the CLI agent (`claude -p`, `codex exec`, `pi --mode json`) once per turn against a LiteLLM endpoint ("agent as a model"). Irrelevant to quota sharing |

## 3. What LiteLLM does NOT have (KeyConnect must add)

1. **Rolling quota windows of subscriptions** (Claude 5h + 7d, Codex primary/secondary). No `anthropic-ratelimit-unified-*` or `x-codex-primary/secondary-*` parsing anywhere in the tree (grep: 0 hits). Budget windows are fixed-duration USD caps, not provider utilisation.
2. **Claude OAuth login + refresh.** Only a static token or client passthrough.
3. **Subscription fee for anything but `chatgpt`.** The set is hard-coded to one provider.
4. **Per-request "premium request" accounting** (Copilot multipliers).
5. **Plan-type abstraction**: there is no single `plan_type` on a deployment; behaviour is spread over price map, the fee table and budgets.
6. **Sharing a % of a subscription** with other users (owner reserve, grants, guest caps).

## 4. Proposed KeyConnect plan-type model (on top of LiteLLM)

| `plan_type` | Capacity unit | Measured by | Cost shown | LiteLLM reuse |
|---|---|---|---|---|
| `metered` | USD | price map / provider-reported cost | actual cost | price map, budgets |
| `prepaid` | balance USD | provider-reported balance cost | balance spent + list-price value | `provider_reported_usage_cost` |
| `subscription_window` | % of each rolling window (5h, 7d, …) | provider utilisation headers, fallback learned capacity | monthly fee + list-price value ("what it bought") | fee table (generalise beyond `chatgpt`), our window tracker |
| `subscription_requests` | premium requests / month | per-request counter × model multiplier | fee + requests used | our counter |
| `rate_limited` | RPM/TPM | `x-ratelimit-remaining-*` | cost or 0 | deployment rpm/tpm |
| `unlimited` | none (concurrency only) | — | fee (optional) + list-price value | custom pricing = 0 |

Sharing rules (public %, grants, owner reserve) apply to the capacity unit of each plan type.
