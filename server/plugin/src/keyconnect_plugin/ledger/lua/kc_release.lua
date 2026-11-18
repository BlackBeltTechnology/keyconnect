-- KEYS: reservation, account_reservations, reservation_expiry, inflight
-- ARGV: request_id
-- 1 released | 0 unknown
local rid = ARGV[1]
local acct = redis.call("HGET", KEYS[1], "account_id")
redis.call("DEL", KEYS[1])
local e = kc_entry(KEYS[2], rid)
if e then
  redis.call("HDEL", KEYS[2], rid)
  kc_inflight_decr(KEYS[4], e.user)
end
if acct then
  redis.call("ZREM", KEYS[3], rid .. "@" .. acct)
end
if e then
  return 1
end
return 0
