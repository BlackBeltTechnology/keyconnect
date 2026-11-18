-- KEYS: reservation, account_reservations, reservation_expiry, inflight
-- ARGV: request_id, account_id, user_id, lane, amount, unit, now_ms, ttl_ms
-- 1 reserved | 0 already held on this account. A hold on another account is released first.
local rid, acct, user, lane, amount, unit = ARGV[1], ARGV[2], ARGV[3], ARGV[4], ARGV[5], ARGV[6]
local now, ttl = tonumber(ARGV[7]), tonumber(ARGV[8])
local held = redis.call("HGET", KEYS[1], "account_id")
if held == acct and redis.call("HEXISTS", KEYS[2], rid) == 1 then
  return 0
end
if held and held ~= acct then
  kc_drop_hold(rid, held)
end
local expires = now + ttl
redis.call("DEL", KEYS[1])
redis.call("HSET", KEYS[1], "account_id", acct, "user_id", user, "lane", lane, "amount", amount, "unit", unit,
  "heartbeat_ms", now)
redis.call("PEXPIRE", KEYS[1], ttl)
redis.call("HSET", KEYS[2], rid, user .. "|" .. lane .. "|" .. amount .. "|" .. expires)
redis.call("ZADD", KEYS[3], expires, rid .. "@" .. acct)
redis.call("HINCRBY", KEYS[4], user, 1)
return 1
