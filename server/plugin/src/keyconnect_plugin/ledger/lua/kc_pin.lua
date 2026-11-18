-- KEYS: pin (kc:pin:{key_hash}:{conv_hash}), account_pins of ARGV account_id
-- ARGV: account_id, model, now_ms, ttl_ms
-- 1 set. Sets or refreshes the pin (1 h TTL), moves it off a previous account's pin set.
local acct, model, now, ttl = ARGV[1], ARGV[2], tonumber(ARGV[3]), tonumber(ARGV[4])
local member = string.sub(KEYS[1], 8)
local prev = redis.call("HGET", KEYS[1], "account_id")
if prev and prev ~= acct then
  redis.call("ZREM", "kc:acct:" .. prev .. ":pins", member)
  redis.call("DEL", KEYS[1])
end
if prev ~= acct then
  redis.call("HSET", KEYS[1], "created_ms", now)
end
redis.call("HSET", KEYS[1], "account_id", acct, "model", model)
redis.call("PEXPIRE", KEYS[1], ttl)
redis.call("ZREMRANGEBYSCORE", KEYS[2], "-inf", now)
redis.call("ZADD", KEYS[2], now + ttl, member)
return 1
