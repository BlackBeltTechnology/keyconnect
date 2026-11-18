-- KEYS: window, account_windows, tokens_per_pct
-- ARGV: window, used_pct, reset_ms, source (header|endpoint), observed_ms, length_s, weighted_tokens
-- 1 applied | 0 older than the stored snapshot.
-- Tokens per percent (quota attribution): header snapshots add the request's weighted tokens to
-- `tokens_since`; a positive used-percent delta sets rate = tokens_since / delta. A delta of 0 keeps
-- accumulating; a negative delta (window reset) keeps the rate and restarts the count.
local win, used, reset, source = ARGV[1], tonumber(ARGV[2]), ARGV[3], ARGV[4]
local observed, length_s, wt = tonumber(ARGV[5]), ARGV[6], tonumber(ARGV[7]) or 0
local stored = tonumber(redis.call("HGET", KEYS[1], "observed_ms") or "-1")
if observed < stored then
  return 0
end
redis.call("HSET", KEYS[1], "used_pct", ARGV[2], "reset_ms", reset, "source", source, "observed_ms", ARGV[5],
  "length_s", length_s)
redis.call("SADD", KEYS[2], win)
if source == "header" then
  local last = redis.call("HGET", KEYS[3], "last_used_pct")
  local since = (tonumber(redis.call("HGET", KEYS[3], "tokens_since") or "0") or 0) + wt
  if last then
    local delta = used - tonumber(last)
    if delta > 0 then
      redis.call("HSET", KEYS[3], "rate", tostring(since / delta))
      since = 0
    elseif delta < 0 then
      since = 0
    end
  end
  redis.call("HSET", KEYS[3], "last_used_pct", ARGV[2], "tokens_since", tostring(since))
end
return 1
