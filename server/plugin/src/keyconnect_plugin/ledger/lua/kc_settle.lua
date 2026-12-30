-- KEYS: reservation, account_reservations, reservation_expiry, inflight, spend, gift_spend, cost_history, shared_spend,
--   account_windows
-- ARGV: request_id, now_ms, cost_pct, cost_usd, weighted_tokens, list_usd, account_id, lane_field
-- 2 settled and attributed here | 1 settled | 0 already settled. Releases the hold and records the cost: rolling 7-day spend of the account
-- (member `<request_id>|<usd>`, idempotent), the gift's spend when the hold was on a gift lane, the group's spend
-- on a provider shared with all groups when it was on a `shared:<group>` lane (D18), and the
-- caller's cost history (last 20). cost_pct is attributed by the hook (attribution hash), not stored here.
-- An account without quota headers is attributed here (D1a): in every window read from its usage endpoint the request
-- counts by estimate (tokens / rate, 0.5% before a rate is known; never past 100%), in the window's used percent and
-- in the lane's, and is kept in `pending_use` until the next reading replaces it.
local rid, now = ARGV[1], tonumber(ARGV[2])
local usd, wt, list_usd = ARGV[4], ARGV[5], ARGV[6]
local week = 7 * 86400 * 1000
local member = rid .. "|" .. usd
local acct = redis.call("HGET", KEYS[1], "account_id")
local lane = redis.call("HGET", KEYS[1], "lane")
local e = kc_entry(KEYS[2], rid)
if e then
  lane = lane or e.lane
  redis.call("HDEL", KEYS[2], rid)
  kc_inflight_decr(KEYS[4], e.user)
end
redis.call("DEL", KEYS[1])
if acct then
  redis.call("ZREM", KEYS[3], rid .. "@" .. acct)
end
if redis.call("ZSCORE", KEYS[5], member) then
  return 0
end
redis.call("ZADD", KEYS[5], now, member)
redis.call("ZREMRANGEBYSCORE", KEYS[5], "-inf", now - week)
redis.call("PEXPIRE", KEYS[5], week + 86400 * 1000)
local lane_spend = nil
if lane and string.sub(lane, 1, 5) == "gift:" then
  lane_spend = KEYS[6]
elseif lane and string.sub(lane, 1, 7) == "shared:" then
  lane_spend = KEYS[8]
end
if lane_spend then
  redis.call("ZADD", lane_spend, now, member)
  redis.call("ZREMRANGEBYSCORE", lane_spend, "-inf", now - week)
  redis.call("PEXPIRE", lane_spend, week + 86400 * 1000)
end
redis.call("LPUSH", KEYS[7], wt .. "|" .. list_usd)
redis.call("LTRIM", KEYS[7], 0, 19)
redis.call("EXPIRE", KEYS[7], 30 * 86400)
local account, field = ARGV[7], ARGV[8]
if field == "" or not kc_by_readings(account) then
  return 1
end
local result = 1
local keep = 40 * 86400 * 1000
for _, w in ipairs(redis.call("SMEMBERS", KEYS[9])) do
  local id = account .. ":" .. w
  local h = redis.call("HMGET", "kc:win:" .. id, "source", "used_pct", "reset_ms")
  if h[1] == "endpoint" then
    local rate = tonumber(redis.call("HGET", "kc:tpp:" .. id, "rate") or "0")
    local used = tonumber(h[2])
    local est = math.max(0, math.min(rate > 0 and tonumber(wt) / rate or 0.5, 100 - used))
    local attr, pend = "kc:attr:" .. id .. ":" .. h[3], "kc:pend:" .. id
    redis.call("HSET", "kc:win:" .. id, "used_pct", kc_num(used + est))
    redis.call("HSET", attr, field, kc_num(tonumber(redis.call("HGET", attr, field) or "0") + est))
    redis.call("PEXPIRE", attr, keep)
    redis.call("ZADD", pend, now, wt .. "|" .. kc_num(est) .. "|" .. rid .. "|" .. field)
    redis.call("PEXPIRE", pend, keep)
    result = 2
  end
end
return result
