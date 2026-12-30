-- KEYS: window, account_windows, tokens_per_pct, pending_use
-- ARGV: window, observed_ms, account_id
-- 1 forgotten | 0 unknown, or a newer snapshot was stored. A fully readable usage answer no longer lists the window
-- (D1c): its snapshot, lane use and rate go, so it can't turn stale and close the account.
local h = redis.call("HMGET", KEYS[1], "observed_ms", "reset_ms")
if not h[1] or tonumber(h[1]) > tonumber(ARGV[2]) then
  return 0
end
redis.call("DEL", KEYS[1], KEYS[3], KEYS[4])
if h[2] then
  redis.call("DEL", "kc:attr:" .. ARGV[3] .. ":" .. ARGV[1] .. ":" .. h[2])
end
redis.call("SREM", KEYS[2], ARGV[1])
return 1
