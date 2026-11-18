-- KEYS: cooldown
-- ARGV: now_ms
-- 1 if a streak or a back-off was reset (first success). A provider reset (429 with reset) still ahead stays.
local now = tonumber(ARGV[1])
local s429 = tonumber(redis.call("HGET", KEYS[1], "streak_429") or "0")
local s5xx = tonumber(redis.call("HGET", KEYS[1], "streak_5xx") or "0")
local until_ms = tonumber(redis.call("HGET", KEYS[1], "until_ms") or "0")
local reset = tonumber(redis.call("HGET", KEYS[1], "reset_ms") or "0")
if s429 == 0 and s5xx == 0 and until_ms <= now then
  return 0
end
local keep = 0
if reset > now then
  keep = reset
end
redis.call("HSET", KEYS[1], "streak_429", 0, "streak_5xx", 0, "until_ms", string.format("%d", keep), "last_ms", now)
return 1
