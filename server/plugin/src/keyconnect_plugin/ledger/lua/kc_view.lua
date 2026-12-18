-- KEYS: group_accounts, queue, pin, cost_history, group_rules
-- ARGV: now_ms, active_ms, week_ms, dollar plans (comma-separated), group_id, deployment ids...
-- The strategy's routing view in one round trip (routing latency budget). Per-account keys are derived from
-- the `kc:` patterns in ledger/keys.py. Returns
--   { queue, pin_account|false, cost_history, accounts, group_rules JSON|false }
--   account = { id, head, models, cooldown, resv, inflight, active (withscores), pins, spend_7d,
--               windows = { {name, hash, rate|false, attribution}... }, gifts = { {id, hash, spend_7d}... },
--               model cooldowns (`kc:coolm:<id>` hash: model -> JSON),
--               shared = false | { cap|false, group spend_7d, oldest group spend ts|false } }
-- Hashes are flat field/value lists; sums are strings (%.17g). Only accounts whose deployment_id is in ARGV[6..].
-- A provider shared with all groups (`shared_all` 1, D18) is in the group's account set only when keyconnect-api
-- listed the group; its `shared` entry carries the caller's group cap and the group's 7-day spend on it.
-- The 7-day spend (account and gift) is summed only for dollar plans, the only ones that use it: it costs one
-- step per request of the last week.
-- Accounts of other groups are added only when the caller's queue holds a gift on them (ask-only groups):
-- routing uses them only on that gift's lane.
local now, active_ms, week_ms = tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
local dollar = {}
for _, p in ipairs(kc_split(ARGV[4], ",")) do
  dollar[p] = true
end
local gid = ARGV[5]
local deployments = {}
for i = 6, #ARGV do
  deployments[ARGV[i]] = true
end

local function sum_tail(members)
  local s = 0
  for _, m in ipairs(members) do
    local p = kc_split(m, "|")
    s = s + tonumber(p[#p])
  end
  return string.format("%.17g", s)
end

local function field(flat, name)
  for i = 1, #flat, 2 do
    if flat[i] == name then
      return flat[i + 1]
    end
  end
  return nil
end

local ids = redis.call("SMEMBERS", KEYS[1])
local queue = redis.call("LRANGE", KEYS[2], 0, -1)
local listed = {}
for _, a in ipairs(ids) do
  listed[a] = true
end
for _, item in ipairs(queue) do
  if string.sub(item, 1, 5) == "gift:" then
    local ga = redis.call("HGET", "kc:gift:" .. string.sub(item, 6), "account_id")
    if ga and not listed[ga] then
      listed[ga] = true
      ids[#ids + 1] = ga
    end
  end
end
table.sort(ids)
local week_from = string.format("%d", now - week_ms + 1)
local accounts = {}
for _, a in ipairs(ids) do
  local head = redis.call("HGETALL", "kc:acct:" .. a)
  local dep = field(head, "deployment_id")
  if dep and deployments[dep] then
    local metered = dollar[field(head, "plan") or "subscription_window"]
    local wins = redis.call("SMEMBERS", "kc:acct:" .. a .. ":windows")
    table.sort(wins)
    local windows = {}
    for _, w in ipairs(wins) do
      local wh = redis.call("HGETALL", "kc:win:" .. a .. ":" .. w)
      if #wh > 0 then
        local reset = field(wh, "reset_ms") or "0"
        local rate = redis.call("HGET", "kc:tpp:" .. a .. ":" .. w, "rate")
        local attr = redis.call("HGETALL", "kc:attr:" .. a .. ":" .. w .. ":" .. reset)
        windows[#windows + 1] = { w, wh, rate, attr }
      end
    end
    local gids = redis.call("SMEMBERS", "kc:acct:" .. a .. ":gifts")
    table.sort(gids)
    local gifts = {}
    for _, g in ipairs(gids) do
      local gh = redis.call("HGETALL", "kc:gift:" .. g)
      if #gh > 0 then
        local gs = metered and sum_tail(redis.call("ZRANGEBYSCORE", "kc:giftspend:" .. g, week_from, "+inf")) or "0"
        gifts[#gifts + 1] = { g, gh, gs }
      end
    end
    local shared = false
    if field(head, "shared_all") == "1" then
      local gs = redis.call("ZRANGEBYSCORE", "kc:sharedspend:" .. a .. ":" .. gid, week_from, "+inf", "WITHSCORES")
      local members = {}
      for i = 1, #gs, 2 do
        members[#members + 1] = gs[i]
      end
      shared = { redis.call("HGET", "kc:acct:" .. a .. ":caps", gid), sum_tail(members), gs[2] or false }
    end
    accounts[#accounts + 1] = {
      a,
      head,
      redis.call("SMEMBERS", "kc:acct:" .. a .. ":models"),
      redis.call("HGETALL", "kc:cool:" .. a),
      redis.call("HGETALL", "kc:acct:" .. a .. ":resv"),
      redis.call("HGETALL", "kc:inflight:" .. a),
      redis.call("ZRANGEBYSCORE", "kc:active:" .. a, string.format("%d", now - active_ms), "+inf", "WITHSCORES"),
      redis.call("ZCOUNT", "kc:acct:" .. a .. ":pins", string.format("%d", now), "+inf"),
      metered and sum_tail(redis.call("ZRANGEBYSCORE", "kc:spend:" .. a, week_from, "+inf")) or "0",
      windows,
      gifts,
      redis.call("HGETALL", "kc:coolm:" .. a),
      shared,
    }
  end
end
return {
  queue,
  redis.call("HGET", KEYS[3], "account_id"),
  redis.call("LRANGE", KEYS[4], 0, 19),
  accounts,
  redis.call("GET", KEYS[5]),
}
