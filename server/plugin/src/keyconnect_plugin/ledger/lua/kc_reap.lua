-- KEYS: reservation_expiry
-- ARGV: now_ms, limit
-- number of expired reservations released (10 min after the last heartbeat)
local now, limit = ARGV[1], tonumber(ARGV[2])
local due = redis.call("ZRANGEBYSCORE", KEYS[1], "-inf", now, "LIMIT", 0, limit)
for _, m in ipairs(due) do
  local at = string.find(m, "@", 1, true)
  local rid, acct = string.sub(m, 1, at - 1), string.sub(m, at + 1)
  kc_drop_hold(rid, acct)
  if redis.call("HGET", "kc:resv:" .. rid, "account_id") == acct then
    redis.call("DEL", "kc:resv:" .. rid)
  end
end
return #due
