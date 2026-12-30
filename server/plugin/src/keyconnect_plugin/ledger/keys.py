"""redis-kc ledger contract: every key, its type, TTL, writer and readers (design D1, F9; frozen in wave 0).

Rules for every key below:
- Prefix `kc:`. Ids are KeyConnect ids (Keycloak user/group ids, account uuids, gift uuids); never secrets.
  An API key appears only as LiteLLM's hashed token (`key_hash`), never in clear.
- Times are epoch milliseconds (`*_ms`, from `keyconnect_plugin.clock.now()` * 1000). Percent values are
  0..100 floats, dollars are USD floats, both as decimal strings.
- Writes that must agree with each other go through the Lua ops in `OPS` (atomic); plain HSET/SET is
  allowed only where `writer` is a single process role and the key has no cross-key invariant.
- "durable" keys are a mirror of Postgres (system of record) written by keyconnect-api on every change and
  rehydrated at start; "ephemeral" keys live only here and are never restored (pins, reservations).
- Readers: `strategy` (routing strategy, hot path), `hooks` (plugin callbacks), `api` (keyconnect-api).

Changing this file is a contract change: see docs/architecture.md "Shared files".
"""

from dataclasses import dataclass
from enum import StrEnum

PREFIX = "kc:"


class KeyType(StrEnum):
    STRING = "string"
    HASH = "hash"
    SET = "set"
    ZSET = "zset"
    LIST = "list"
    STREAM = "stream"


@dataclass(frozen=True)
class KeySpec:
    pattern: str  # `{name}` placeholders, filled by the builder of the same name
    type: KeyType
    ttl_s: int | None  # None = no TTL
    writer: str
    readers: str
    durable: bool  # mirrored from Postgres (rehydrated) vs ephemeral
    doc: str


SPECS: dict[str, KeySpec] = {}


def _spec(
    name: str, pattern: str, type_: KeyType, ttl_s: int | None, writer: str, readers: str, durable: bool, doc: str
):
    SPECS[name] = KeySpec(pattern, type_, ttl_s, writer, readers, durable, doc)

    def build(**ids: str) -> str:
        return pattern.format(**ids)

    build.__name__ = name
    build.__doc__ = doc
    return build


H = KeyType.HASH
# ---------------------------------------------------------------- membership and rules (durable, writer: api)
mirror_version = _spec(
    "mirror_version",
    "kc:mirror:version",
    KeyType.STRING,
    None,
    "api (WP-sync)",
    "strategy, hooks",
    True,
    "INCR on every mirror write; replicas reload their 30 s in-memory copy early when it moved.",
)
mirror_ready = _spec(
    "mirror_ready",
    "kc:mirror:ready",
    KeyType.STRING,
    None,
    "api (WP-sync)",
    "strategy (readiness)",
    True,
    "Epoch ms of the last completed rehydrate from Postgres. Absent = replica not ready (gateway-runtime).",
)
user = _spec(
    "user",
    "kc:user:{user_id}",
    H,
    None,
    "api (WP-sync)",
    "strategy, hooks, api",
    True,
    "group_id (home group, '' without one), group_state one|none, enabled 0|1 (0 = suspended), is_admin 0|1.",
)
group_members = _spec(
    "group_members",
    "kc:group:{group_id}:members",
    KeyType.SET,
    None,
    "api (WP-sync)",
    "strategy, api",
    True,
    "User ids with exactly this one group.",
)
group_rules = _spec(
    "group_rules",
    "kc:group:{group_id}:rules",
    KeyType.STRING,
    None,
    "api (WP-sync)",
    "strategy, api",
    True,
    "JSON of the last valid `keyconnect.sharing` rules merged over realm defaults (litellm-admin).",
)
group_accounts = _spec(
    "group_accounts",
    "kc:group:{group_id}:accounts",
    KeyType.SET,
    None,
    "api (WP-accounts)",
    "strategy",
    True,
    "Account ids of the group (any status; the strategy filters on `account.status`).",
)
account = _spec(
    "account",
    "kc:acct:{account_id}",
    H,
    None,
    "api (WP-accounts; sharing fields WP-sharing)",
    "strategy, hooks",
    True,
    "owner, group, provider, family, plan, status (active|needs_login|refresh_failing|paused|admin_disabled|removed), "
    "deployment_id, token_expires_ms, sharing 0|1, limit_pct, leftovers 0|1, weekly_budget_usd, parallel_limit, "
    "quota_headers (provider definition `quota.headers`, e.g. anthropic_unified|codex; absent = none), "
    "request_allowance (subscription_requests: monthly requests), multipliers (JSON bare model id -> request "
    "multiplier, provider definition `quota.multipliers`), shared_all 1 = a provider shared with all groups (D18: "
    "owner and group empty, caps in `shared_caps`).",
)
shared_caps = _spec(
    "shared_caps",
    "kc:acct:{account_id}:caps",
    H,
    None,
    "api (WP-accounts)",
    "strategy, api",
    True,
    "Provider shared with all groups (D18): group id -> effective cap, percent of the weekly budget (a key) or of each "
    "limit window (a sign-in, D30). The same groups "
    "list the account in `group_accounts` (explicit, never a wildcard); a group not here is not served.",
)
account_models = _spec(
    "account_models",
    "kc:acct:{account_id}:models",
    KeyType.SET,
    None,
    "api (WP-accounts)",
    "strategy",
    True,
    "Allowed provider-prefixed model ids (the account allow-list, `kc_models`).",
)
deployment_account = _spec(
    "deployment_account",
    "kc:deploy:{deployment_id}",
    KeyType.STRING,
    None,
    "api (WP-accounts)",
    "strategy, hooks",
    True,
    "LiteLLM deployment id -> account id (model_info is display only, never read for enforcement).",
)
gift = _spec(
    "gift",
    "kc:gift:{gift_id}",
    H,
    None,
    "api (WP-sharing)",
    "strategy, hooks",
    True,
    "account_id, giver, receiver, amount, unit pct|usd, status active|paused, ends_ms (0 = until stopped), "
    "approved_ms.",
)
account_gifts = _spec(
    "account_gifts",
    "kc:acct:{account_id}:gifts",
    KeyType.SET,
    None,
    "api (WP-sharing)",
    "strategy",
    True,
    "Gift ids given from the account that are active or paused.",
)
queue = _spec(
    "queue",
    "kc:queue:{user_id}",
    KeyType.LIST,
    None,
    "api (WP-sharing)",
    "strategy",
    True,
    "Ordered items `own:<account_id>` | `gift:<gift_id>` | `spare`; `spare` is always last.",
)

# ---------------------------------------------------------------- usage (ephemeral unless noted)
window = _spec(
    "window",
    "kc:win:{account_id}:{window}",
    H,
    None,
    "hooks (headers), api (WP-accounts usage fetchers)",
    "strategy, api",
    False,
    "Snapshot used_pct, reset_ms, source header|endpoint, observed_ms, length_s. `window` e.g. 5h, 7d, 1mo. Accounts "
    "without quota headers also read_pct (the last reading; used_pct adds the estimates since) and asked_ms.",
)
account_windows = _spec(
    "account_windows",
    "kc:acct:{account_id}:windows",
    KeyType.SET,
    None,
    "hooks, api (WP-accounts)",
    "strategy",
    False,
    "Window names known for the account.",
)
tokens_per_pct = _spec(
    "tokens_per_pct",
    "kc:tpp:{account_id}:{window}",
    H,
    None,
    "hooks",
    "strategy, hooks",
    False,
    "Observed price-weighted tokens per percent: rate, last_used_pct, tokens_since (quota attribution).",
)
pending_use = _spec(
    "pending_use",
    "kc:pend:{account_id}:{window}",
    KeyType.ZSET,
    40 * 86400,
    "Lua ops only",
    "Lua ops only",
    False,
    "Accounts without quota headers: requests no reading has measured yet, score the settle time, member "
    "`<weighted_tokens>|<estimated percent>|<request_id>|<lane field of attribution>` (request_id `-`: tokens of a lane "
    "that no reading saw increase).",
)
attribution = _spec(
    "attribution",
    "kc:attr:{account_id}:{window}:{reset_ms}",
    H,
    40 * 86400,
    "hooks",
    "api (WP-kpi)",
    False,
    "Estimated window percent per source in this window: fields `own`, `spare:<user_id>`, `gift:<gift_id>`, "
    "`shared:<group_id>` (a sign-in shared with all groups: its cap is checked against it).",
)
pace = _spec(
    "pace",
    "kc:pace:{account_id}:{window}:{subject}",
    KeyType.ZSET,
    200 * 86400,
    "hooks",
    "strategy",
    False,
    "Usage per complete bucket (member bucket_start_ms, score pct); subject `owner` or `gift:<gift_id>`.",
)
spend = _spec(
    "spend",
    "kc:spend:{account_id}",
    KeyType.ZSET,
    8 * 86400,
    "hooks",
    "strategy, api (WP-kpi)",
    False,
    "Rolling 7-day settled spend: member `<request_id>|<usd>`, score ts_ms; trimmed past 7 days.",
)
shared_spend = _spec(
    "shared_spend",
    "kc:sharedspend:{account_id}:{group_id}",
    KeyType.ZSET,
    8 * 86400,
    "hooks",
    "strategy, api",
    False,
    "A group's spend on a provider shared with all groups (lane `shared:<group>`) in the rolling 7 days, same shape "
    "as `spend`; checked against the group's cap.",
)
gift_spend = _spec(
    "gift_spend",
    "kc:giftspend:{gift_id}",
    KeyType.ZSET,
    8 * 86400,
    "hooks",
    "strategy",
    False,
    "Receiver spend through a dollar gift in the rolling 7 days, same shape as `spend`.",
)
cost_history = _spec(
    "cost_history",
    "kc:hist:{user_id}:{model}",
    KeyType.LIST,
    30 * 86400,
    "hooks",
    "strategy",
    False,
    "Last 20 requests of the caller on the model: `<weighted_tokens>|<list_usd>` (reservation estimate).",
)

# ---------------------------------------------------------------- in-flight state (ephemeral)
reservation = _spec(
    "reservation",
    "kc:resv:{request_id}",
    H,
    600,
    "strategy (reserve), hooks (settle/release)",
    "strategy, hooks",
    False,
    "account_id, user_id, lane own|spare|gift:<id>, amount, unit pct|usd|slot, heartbeat_ms. "
    "Renewed every 2 min while the request is open; expires 10 min after the last heartbeat.",
)
account_reservations = _spec(
    "account_reservations",
    "kc:acct:{account_id}:resv",
    H,
    None,
    "Lua ops only",
    "strategy",
    False,
    "request_id -> `<user_id>|<lane>|<amount>|<expires_ms>`; summed for in-flight usage.",
)
reservation_expiry = _spec(
    "reservation_expiry",
    "kc:resv:expiry",
    KeyType.ZSET,
    None,
    "Lua ops only",
    "reaper (api WP-gateway)",
    False,
    "member `<request_id>@<account_id>`, score expires_ms; the reaper releases expired members.",
)
cooldown = _spec(
    "cooldown",
    "kc:cool:{account_id}",
    H,
    31 * 86400 + 3600,
    "hooks (failure/success)",
    "strategy, api",
    False,
    "until_ms, reason 429|5xx|timeout|overload, streak_429, streak_5xx, last_ms. Persisted by api from the "
    "signal stream (durable in Postgres `cooldowns`, rehydrated by api at start).",
)
cooldown_model = _spec(
    "cooldown_model",
    "kc:coolm:{account_id}",
    H,
    600,
    "hooks (failure)",
    "strategy",
    False,
    "Per-(account, model) refusal cooldowns: field = model, value = JSON {until_ms, streak, last_ms, status, type, "
    "message} (provider status, error type and secret-scrubbed message). 30 s doubling to 5 min; the account's "
    "other models keep routing. Short-lived, not persisted.",
)
pin = _spec(
    "pin",
    "kc:pin:{key_hash}:{conv_hash}",
    H,
    3600,
    "strategy",
    "strategy",
    False,
    "account_id, model, created_ms. Scoped to the API key; 1 h TTL refreshed on each kept turn.",
)
pin_response = _spec(
    "pin_response",
    "kc:pinresp:{response_id}",
    KeyType.STRING,
    3600,
    "hooks",
    "strategy",
    False,
    "Response id KeyConnect routed -> conv_hash (only such `previous_response_id` values are conversation keys).",
)
pin_response_group = _spec(
    "pin_response_group",
    "kc:pinrespgrp:{response_id}",
    KeyType.STRING,
    3600,
    "hooks",
    "hooks",
    False,
    "Response id KeyConnect routed -> group_id of the caller then: a later turn from another group gets a 409 "
    "`keyconnect_conversation_moved` (identity: group changes propagate), never LiteLLM's 403.",
)
account_pins = _spec(
    "account_pins",
    "kc:acct:{account_id}:pins",
    KeyType.ZSET,
    None,
    "strategy",
    "strategy, api (WP-kpi)",
    False,
    "member `<key_hash>:<conv_hash>`, score expires_ms; count = pinned conversations (spare tie-break).",
)
active = _spec(
    "active",
    "kc:active:{account_id}",
    KeyType.ZSET,
    None,
    "strategy",
    "strategy",
    False,
    "member user_id, score last_ms; people active through the spare lane in the last 15 min (fair split).",
)
inflight = _spec(
    "inflight",
    "kc:inflight:{account_id}",
    H,
    None,
    "Lua ops only",
    "strategy",
    False,
    "user_id -> open request count (concurrency plans: owner slot and equal split).",
)
refresh_requested = _spec(
    "refresh_requested",
    "kc:refreshreq:{account_id}",
    KeyType.STRING,
    60,
    "hooks, strategy",
    "hooks, strategy",
    False,
    "SET NX EX 60 before emitting a refresh signal: at most one refresh ask per account per 60 s.",
)

# ---------------------------------------------------------------- streams (see keyconnect_plugin.events)
request_stream = _spec(
    "request_stream",
    "kc:stream:requests",
    KeyType.STREAM,
    None,
    "hooks",
    "api (WP-kpi consumer)",
    False,
    "One `RequestEvent` per model request; trimmed by MINID to 24 h.",
)
request_stream_dropped = _spec(
    "request_stream_dropped",
    "kc:stream:requests:dropped",
    KeyType.STRING,
    None,
    "api (WP-kpi)",
    "api",
    False,
    "Count of events trimmed before consumption (operator alert).",
)
signal_stream = _spec(
    "signal_stream",
    "kc:stream:signals",
    KeyType.STREAM,
    None,
    "hooks, strategy",
    "api",
    False,
    "`Signal` messages: cooldown changes (persisted), refresh requests; trimmed by MINID to 24 h.",
)

# ---------------------------------------------------------------- keyconnect-api private state
api_session_lock = _spec(
    "api_session_lock",
    "kc:api:sesslock:{session_id}",
    KeyType.STRING,
    10,
    "api (WP-websec)",
    "api",
    False,
    "SET NX PX 10000: single-flight OIDC refresh per web session across api replicas.",
)
api_login_txn = _spec(
    "api_login_txn",
    "kc:api:logintxn:{txn_id}",
    H,
    600,
    "api (WP-websec)",
    "api",
    False,
    "BFF login record `{binding}.{state}`: kind, state, nonce, PKCE verifier, return_to (cookie `__Host-kc-login`"
    " holds the binding).",
)
api_login_binding = _spec(
    "api_login_binding",
    "kc:api:loginbind:{binding}",
    KeyType.SET,
    600,
    "api (WP-websec)",
    "api",
    False,
    "States of the sign-ins still pending for one browser binding; the callback clears `__Host-kc-login` when empty.",
)
api_rate = _spec(
    "api_rate",
    "kc:api:rate:{bucket}:{subject}:{window_start}",
    KeyType.STRING,
    3600,
    "api (WP-websec)",
    "api",
    False,
    "Fixed-window counters: bucket signin|api|keys, subject user id or client IP.",
)
api_dup_attempts = _spec(
    "api_dup_attempts",
    "kc:api:dupacct:{user_id}",
    KeyType.ZSET,
    3600,
    "api (WP-accounts)",
    "api",
    False,
    "Duplicate provider-account answers in the rolling hour (6th = 429).",
)
api_passkey_offered = _spec(
    "api_passkey_offered",
    "kc:api:passkeyoffered:{user_id}",
    KeyType.STRING,
    30 * 86400,
    "api (WP-websec)",
    "api",
    False,
    "SET NX EX 30 days when the web sign-in offers a passkey: taken = no offer (lost: one offer too early).",
)
api_logout_jti = _spec(
    "api_logout_jti",
    "kc:api:logoutjti:{jti}",
    KeyType.STRING,
    300,
    "api (WP-websec)",
    "api",
    False,
    "SET NX EX 300 on a back-channel logout token's `jti`: taken = replay, refused (security review 14.2 L3; the "
    "TTL outlives the 2-minute `iat` freshness window plus clock skew).",
)
api_job_lock = _spec(
    "api_job_lock",
    "kc:api:job:{job}",
    KeyType.STRING,
    None,
    "api (any)",
    "api",
    False,
    "SET NX PX: one replica runs a periodic job (catalog, sync, reconcile, reaper, AA fetch); TTL = job period.",
)
cfg_base_hosts = _spec(
    "cfg_base_hosts",
    "kc:cfg:base_hosts",
    KeyType.STRING,
    None,
    "api (catalog runner, from the config file)",
    "strategy",
    True,
    "JSON list of `connect.allowedBaseHosts` (host, .suffix or CIDR): user endpoints that may be http/private.",
)
cfg_compat = _spec(
    "cfg_compat",
    "kc:cfg:compat",
    KeyType.STRING,
    None,
    "api (compat mirror, from the config file)",
    "hooks (deployment pre-call)",
    True,
    "JSON of the validated `compat.claudeCode` (enabled, identity, version, headers); missing = defaults (on).",
)
cfg_short_names = _spec(
    "cfg_short_names",
    "kc:cfg:short_names",
    KeyType.STRING,
    None,
    "api (plugin Models page)",
    "hooks (pre-call)",
    True,
    'JSON {short name: provider-prefixed model id} set by realm admins (admin-plugin "Models page").',
)
cfg_model_settings = _spec(
    "cfg_model_settings",
    "kc:cfg:model_settings",
    KeyType.STRING,
    None,
    "api (plugin Models page)",
    "hooks (pre-call)",
    True,
    'JSON {model id: {timeout, stream_timeout}} in seconds, set by realm admins (admin-plugin "Connection settings per '
    'model and per route"); no secrets.',
)
test_clock = _spec(
    "test_clock",
    "kc:test:clock_offset_ms",
    KeyType.STRING,
    None,
    "tests",
    "clock.now()",
    False,
    "Test clock offset, honoured only with KEYCONNECT_TEST_CLOCK=1.",
)


# ---------------------------------------------------------------- atomic ops (Lua, implemented by WP-gateway)
@dataclass(frozen=True)
class OpSpec:
    keys: tuple[str, ...]  # SPECS names, in KEYS order
    args: tuple[str, ...]  # ARGV names, in order
    returns: str
    caller: str


OPS: dict[str, OpSpec] = {
    "kc_reserve": OpSpec(
        ("reservation", "account_reservations", "reservation_expiry", "inflight"),
        (
            "request_id",
            "account_id",
            "user_id",
            "lane",
            "amount",
            "unit",
            "now_ms",
            "ttl_ms",
            "base_held",
            "slack",
            "user_cap",
        ),
        "1 reserved | 0 already held for this account (idempotent per request id) | -1 room taken: the account's "
        "live holds grew more than `slack` past `base_held` (the decision's view; slack < 0 = no check), or the "
        "user already has `user_cap` requests in flight on it (concurrency plans; < 0 = no check); releases "
        "a hold the same request had on another account first",
        "strategy",
    ),
    "kc_heartbeat": OpSpec(
        ("reservation", "account_reservations", "reservation_expiry"),
        ("request_id", "now_ms", "ttl_ms"),
        "1 renewed | 0 unknown",
        "hooks",
    ),
    "kc_settle": OpSpec(
        (
            "reservation",
            "account_reservations",
            "reservation_expiry",
            "inflight",
            "spend",
            "gift_spend",
            "cost_history",
            "shared_spend",
            "account_windows",
        ),
        ("request_id", "now_ms", "cost_pct", "cost_usd", "weighted_tokens", "list_usd", "account_id", "lane_field"),
        "2 settled and its window percent attributed (account without quota headers) | 1 settled | 0 settled before",
        "hooks (success)",
    ),
    "kc_actual_cost": OpSpec(
        ("spend", "gift_spend", "shared_spend"),
        ("request_id", "usd"),
        "1 replaced | 0 unchanged (no settled spend, or same cost); the actual cost replaces the list price",
        "hooks (actual cost reported after settle)",
    ),
    "kc_release": OpSpec(
        ("reservation", "account_reservations", "reservation_expiry", "inflight"),
        ("request_id",),
        "1 released | 0 unknown",
        "hooks (failure, disconnect), reaper",
    ),
    "kc_reap": OpSpec(("reservation_expiry",), ("now_ms", "limit"), "number of reservations released", "reaper (api)"),
    "kc_observe_window": OpSpec(
        ("window", "account_windows", "tokens_per_pct", "pending_use"),
        (
            "window",
            "used_pct",
            "reset_ms",
            "source",
            "observed_ms",
            "length_s",
            "weighted_tokens",
            "account_id",
            "asked_ms",
        ),
        "1 applied | 0 older than stored snapshot",
        "hooks, api usage fetchers",
    ),
    "kc_forget_window": OpSpec(
        ("window", "account_windows", "tokens_per_pct", "pending_use"),
        ("window", "observed_ms", "account_id"),
        "1 forgotten | 0 unknown or a newer snapshot stored",
        "api usage fetchers",
    ),
    "kc_cooldown": OpSpec(
        ("cooldown",),
        ("now_ms", "reason", "reset_ms"),
        "new until_ms (60 s doubling to 15 min for 429 without reset, 30 s to 5 min for 5xx/timeout, clamped 31 d)",
        "hooks (failure, provider origin only)",
    ),
    "kc_cooldown_clear": OpSpec(("cooldown",), ("now_ms",), "1 if a streak was reset", "hooks (success)"),
    "kc_cooldown_model": OpSpec(
        ("cooldown_model",),
        ("now_ms", "model", "retry_after_ms", "status", "type", "message"),
        "new until_ms of the (account, model) refusal (30 s doubling to 5 min, a Retry-After clamped to 5 min)",
        "hooks (failure, provider per-model refusal)",
    ),
    "kc_pin": OpSpec(("pin", "account_pins"), ("account_id", "model", "now_ms", "ttl_ms"), "1 set", "strategy"),
    "kc_unpin": OpSpec(("pin", "account_pins"), (), "1 removed | 0 none", "strategy"),
    "kc_view": OpSpec(
        ("group_accounts", "queue", "pin", "cost_history", "group_rules"),
        ("now_ms", "active_ms", "week_ms", "dollar_plans", "group_id", "deployment_ids..."),
        "read only: the routing view (queue, pinned account, cost history, every group account on a candidate "
        "deployment with its windows, gifts, holds, active set, pins and, for dollar plans, 7-day spend; for a "
        "provider shared with all groups the caller's group cap, 7-day group spend and its oldest entry; and the "
        "group's rules JSON for its spare order) in one round trip",
        "strategy (state.load)",
    ),
    "kc_mirror_apply": OpSpec(
        ("mirror_version",),
        ("json_ops",),
        "new mirror version; applies a batch of HSET/SADD/SREM/DEL/RPUSH ops on durable keys atomically "
        "(every touched key is also passed in KEYS after mirror_version)",
        "api mirror writers (WP-sync, WP-accounts, WP-sharing)",
    ),
}


def all_patterns() -> list[str]:
    return [s.pattern for s in SPECS.values()]
