-- KEYS: reservation, account_reservations, reservation_expiry
-- ARGV: request_id, now_ms, ttl_ms
-- 1 renewed | 0 unknown (released, settled or expired)
local rid, now, ttl = ARGV[1], tonumber(ARGV[2]), tonumber(ARGV[3])
local acct = redis.call("HGET", KEYS[1], "account_id")
if not acct then
  return 0
end
local e = kc_entry(KEYS[2], rid)
if not e then
  return 0
end
local expires = now + ttl
redis.call("HSET", KEYS[1], "heartbeat_ms", now)
redis.call("PEXPIRE", KEYS[1], ttl)
redis.call("HSET", KEYS[2], rid, e.user .. "|" .. e.lane .. "|" .. e.amount .. "|" .. expires)
redis.call("ZADD", KEYS[3], expires, rid .. "@" .. acct)
return 1
