-- KEYS: window, account_windows, tokens_per_pct, pending_use
-- ARGV: window, used_pct, reset_ms, source (header|endpoint), observed_ms, length_s, weighted_tokens, account_id,
--   asked_ms (when the usage endpoint was asked)
-- 1 applied | 0 older than the stored snapshot.
-- Tokens per percent (quota attribution): header snapshots add the request's weighted tokens to
-- `tokens_since`; a positive used-percent delta sets rate = tokens_since / delta. A delta of 0 keeps
-- accumulating; a negative delta (window reset) keeps the rate and restarts the count.
-- Endpoint reading of an account without quota headers (D1a, D1b): the requests settled before it was asked leave
-- `pending_use` with their estimates, and the measured increase is divided among their lanes by tokens and sets the
-- rate. Without an increase their tokens wait for the next one. Requests settled since keep their estimate. Far below the
-- last reading, or below it after the reset time = a reset: the lanes start at 0 and the new percent is divided. The stored reset time stays while it
-- lies ahead and nothing dropped; the lanes' use moves along when it changes. A rate that no request used since the
-- last reading is forgotten: one that closes the plan to everybody could never be measured again.
local win, used, reset, source = ARGV[1], tonumber(ARGV[2]), ARGV[3], ARGV[4]
local observed, length_s, wt = tonumber(ARGV[5]), ARGV[6], tonumber(ARGV[7]) or 0
local stored = tonumber(redis.call("HGET", KEYS[1], "observed_ms") or "-1")
if observed < stored then
  return 0
end
if source == "endpoint" and kc_by_readings(ARGV[8]) then
  local asked = tonumber(ARGV[9])
  local h = redis.call("HMGET", KEYS[1], "read_pct", "used_pct", "reset_ms", "asked_ms")
  if asked < tonumber(h[4] or "-1") then
    return 0
  end
  local last = tonumber(h[1] or h[2] or used)
  -- a small drop before the known reset is the provider correcting itself, not a new window
  local dropped = used < last - 1e-9 and (used < last / 2 or tonumber(h[3] or "0") <= observed)
  local kept = h[3]
  if not kept or dropped or tonumber(kept) <= observed then
    kept = reset
  end
  -- the requests this reading measured, and those settled since
  local tokens, total, sent = {}, 0, false
  local since, since_sum, waiting = {}, 0, {}
  local known = {}
  local flat = redis.call("ZRANGE", KEYS[4], 0, -1, "WITHSCORES")
  local estimated = {}
  for i = 1, #flat, 2 do
    local p = kc_split(flat[i], "|")
    local tok, est, lane = tonumber(p[1]), tonumber(p[2]), p[4]
    known[lane] = true
    estimated[lane] = (estimated[lane] or 0) + est
    if tonumber(flat[i + 1]) <= asked then
      tokens[lane] = (tokens[lane] or 0) + tok
      total = total + tok
      sent = sent or p[3] ~= "-"
      redis.call("ZREM", KEYS[4], flat[i])
    else
      since_sum = since_sum + est
      waiting[#waiting + 1] = { flat[i], flat[i + 1], p }
    end
  end
  local fit = since_sum > 0 and math.min(1, (100 - used) / since_sum) or 1
  for _, e in ipairs(waiting) do
    local p = e[3]
    local est = tonumber(p[2]) * fit
    since[p[4]] = (since[p[4]] or 0) + est
    if fit < 1 then
      redis.call("ZREM", KEYS[4], e[1])
      redis.call("ZADD", KEYS[4], e[2], p[1] .. "|" .. kc_num(est) .. "|" .. p[3] .. "|" .. p[4])
    end
  end
  -- what earlier readings gave each lane
  local prefix = "kc:attr:" .. ARGV[8] .. ":" .. win .. ":"
  local lanes, lanes_sum = {}, 0
  if h[3] then
    local attr = redis.call("HGETALL", prefix .. h[3])
    for i = 1, #attr, 2 do
      known[attr[i]] = true
      if not dropped then
        lanes[attr[i]] = math.max(0, tonumber(attr[i + 1]) - (estimated[attr[i]] or 0))
        lanes_sum = lanes_sum + lanes[attr[i]]
      end
    end
    redis.call("DEL", prefix .. h[3])
  end
  local most = math.min(last, used)
  local scale = not dropped and lanes_sum > most and most / lanes_sum or 1
  local gain = dropped and used or math.max(0, used - last)
  local target = prefix .. kept
  redis.call("DEL", target)
  for lane in pairs(known) do
    local v = (lanes[lane] or 0) * scale + (since[lane] or 0)
    if total > 0 then
      v = v + gain * (tokens[lane] or 0) / total
    end
    if v > 1e-9 then
      redis.call("HSET", target, lane, kc_num(v))
    end
  end
  redis.call("EXPIRE", target, 40 * 86400)
  if total > 0 and gain > 0 and not dropped then
    redis.call("HSET", KEYS[3], "rate", kc_num(total / gain))
  elseif not sent then
    redis.call("HDEL", KEYS[3], "rate")
  end
  if gain == 0 and not dropped then
    for lane, tok in pairs(tokens) do
      if tok > 0 then
        redis.call("ZADD", KEYS[4], asked, kc_num(tok) .. "|0|-|" .. lane)
      end
    end
    redis.call("EXPIRE", KEYS[4], 40 * 86400)
  end
  redis.call("HSET", KEYS[1], "used_pct", kc_num(used + since_sum * fit), "read_pct", ARGV[2], "reset_ms", kept,
    "source", source, "observed_ms", ARGV[5], "asked_ms", ARGV[9], "length_s", length_s)
  redis.call("SADD", KEYS[2], win)
  return 1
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
