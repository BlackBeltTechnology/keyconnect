-- KEYS: cooldown_model
-- ARGV: now_ms, model, retry_after_ms (0 = none), status, type, message
-- A provider refused one model on the account (Claude subscription 429 without an exhausted window): only that
-- (account, model) cools down. 30 s doubling to 5 min; a Retry-After is used, clamped to 5 min. The streak resets
-- after a quiet period longer than the cap. Expired fields of other models are pruned. Returns the new until_ms.
local now, model, retry_after = tonumber(ARGV[1]), ARGV[2], tonumber(ARGV[3]) or 0
local cap = 300000
local all = redis.call("HGETALL", KEYS[1])
local cur = nil
for i = 1, #all, 2 do
  local ok, v = pcall(cjson.decode, all[i + 1])
  if all[i] == model then
    cur = ok and v or nil
  elseif not ok or (tonumber(v.until_ms or 0) <= now and now - tonumber(v.last_ms or 0) > cap) then
    redis.call("HDEL", KEYS[1], all[i])
  end
end
local streak = 0
if cur and now - tonumber(cur.last_ms or 0) <= cap then
  streak = tonumber(cur.streak or 0)
end
streak = streak + 1
local dur = math.min(30000 * 2 ^ (streak - 1), cap)
if retry_after > 0 then
  dur = math.min(retry_after, cap)
end
local until_ms = now + dur
if cur and tonumber(cur.until_ms or 0) > until_ms then
  until_ms = tonumber(cur.until_ms)
end
redis.call(
  "HSET",
  KEYS[1],
  model,
  cjson.encode({
    until_ms = until_ms,
    streak = streak,
    last_ms = now,
    status = tonumber(ARGV[4]) or 429,
    type = ARGV[5],
    message = ARGV[6],
  })
)
redis.call("PEXPIRE", KEYS[1], 2 * cap)
return string.format("%d", until_ms)
