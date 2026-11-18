-- KEYS: cooldown
-- ARGV: now_ms, reason (429|5xx|timeout), reset_ms (0 = no reset known)
-- new until_ms. 429 with a reset: until the reset, clamped to 31 days. 429 without: 60 s doubling to 15 min.
-- 5xx / timeout: 30 s doubling to 5 min. Separate streaks, each reset by a success (kc_cooldown_clear) or a
-- quiet period longer than its cap. An earlier, later-ending cooldown is kept.
local now, reason, reset = tonumber(ARGV[1]), ARGV[2], tonumber(ARGV[3]) or 0
local max_ms = 31 * 86400 * 1000
local c = redis.call("HGETALL", KEYS[1])
local h = {}
for i = 1, #c, 2 do
  h[c[i]] = c[i + 1]
end
local until_ms = tonumber(h.until_ms or "0")
local dur
if reason == "429" and reset > 0 then
  local u = math.min(reset, now + max_ms)
  redis.call("HSET", KEYS[1], "reset_ms", tostring(u))
  dur = u - now
elseif reason == "429" then
  local streak = tonumber(h.streak_429 or "0")
  if now - tonumber(h.last_429_ms or "0") > 900000 then
    streak = 0
  end
  streak = streak + 1
  dur = math.min(60000 * 2 ^ (streak - 1), 900000)
  redis.call("HSET", KEYS[1], "streak_429", streak, "last_429_ms", now)
elseif reason == "5xx" or reason == "timeout" then
  local streak = tonumber(h.streak_5xx or "0")
  if now - tonumber(h.last_5xx_ms or "0") > 300000 then
    streak = 0
  end
  streak = streak + 1
  dur = math.min(30000 * 2 ^ (streak - 1), 300000)
  redis.call("HSET", KEYS[1], "streak_5xx", streak, "last_5xx_ms", now)
else
  return until_ms
end
until_ms = math.max(until_ms, now + dur)
redis.call("HSET", KEYS[1], "until_ms", string.format("%d", until_ms), "reason", reason, "last_ms", now)
redis.call("PEXPIRE", KEYS[1], max_ms + 3600000)
return until_ms
