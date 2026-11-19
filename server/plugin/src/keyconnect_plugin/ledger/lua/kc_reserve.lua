-- KEYS: reservation, account_reservations, reservation_expiry, inflight
-- ARGV: request_id, account_id, user_id, lane, amount, unit, now_ms, ttl_ms, base_held, slack, user_cap
-- 1 reserved | 0 already held on this account | -1 room taken (live holds on the account grew more than
-- slack past base_held, the decision's view; slack < 0 = no check) or the user already has user_cap requests in
-- flight on the account (user_cap < 0 = no check). A hold on another account is released first.
local rid, acct, user, lane, amount, unit = ARGV[1], ARGV[2], ARGV[3], ARGV[4], ARGV[5], ARGV[6]
local now, ttl = tonumber(ARGV[7]), tonumber(ARGV[8])
local held = redis.call("HGET", KEYS[1], "account_id")
if held == acct and redis.call("HEXISTS", KEYS[2], rid) == 1 then
  return 0
end
local base, slack = tonumber(ARGV[9] or "0"), tonumber(ARGV[10] or "-1")
if slack >= 0 then
  local total = 0
  local all = redis.call("HGETALL", KEYS[2])
  for i = 1, #all, 2 do
    local _, _, a, exp = string.find(all[i + 1], "^[^|]*|[^|]*|([^|]*)|([^|]*)$")
    if all[i] ~= rid and exp and tonumber(exp) > now then
      total = total + tonumber(a)
    end
  end
  if total - base > slack + 1e-9 then
    return -1
  end
end
local cap = tonumber(ARGV[11] or "-1")
if cap >= 0 and tonumber(redis.call("HGET", KEYS[4], user) or "0") + 1 > cap then
  return -1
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
