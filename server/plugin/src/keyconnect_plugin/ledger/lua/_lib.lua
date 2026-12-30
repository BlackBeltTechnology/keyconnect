-- Shared helpers, prepended to every op by ledger/ops.py (Redis has no include).
-- Keys of another account (a hold the request had elsewhere) are derived from the `kc:` patterns in
-- ledger/keys.py; redis-kc is a single instance, never a cluster.

local function kc_split(s, sep)
  local out, start = {}, 1
  while true do
    local i = string.find(s, sep, start, true)
    if not i then
      out[#out + 1] = string.sub(s, start)
      return out
    end
    out[#out + 1] = string.sub(s, start, i - 1)
    start = i + 1
  end
end

-- Entry in kc:acct:{account}:resv is `<user_id>|<lane>|<amount>|<expires_ms>`.
local function kc_entry(acct_resv_key, rid)
  local raw = redis.call("HGET", acct_resv_key, rid)
  if not raw then
    return nil
  end
  local p = kc_split(raw, "|")
  return { user = p[1], lane = p[2], amount = p[3], expires = p[4] }
end

local function kc_inflight_decr(inflight_key, user)
  if not user or user == "" then
    return
  end
  local n = redis.call("HINCRBY", inflight_key, user, -1)
  if n <= 0 then
    redis.call("HDEL", inflight_key, user)
  end
end

-- Drop the hold of request `rid` on `acct`; returns the parsed entry or nil when there was none.
local function kc_drop_hold(rid, acct)
  local acct_resv = "kc:acct:" .. acct .. ":resv"
  local e = kc_entry(acct_resv, rid)
  redis.call("ZREM", "kc:resv:expiry", rid .. "@" .. acct)
  if e then
    redis.call("HDEL", acct_resv, rid)
    kc_inflight_decr("kc:inflight:" .. acct, e.user)
  end
  return e
end

-- A subscription whose provider sends no quota headers (Z.ai, Kimi, Gemini): only readings of its usage endpoint
-- measure it, and requests count by estimate in between (kc_settle, kc_observe_window).
local function kc_by_readings(acct)
  local h = redis.call("HMGET", "kc:acct:" .. acct, "plan", "quota_headers")
  return h[1] == "subscription_window" and (not h[2] or h[2] == "")
end

local function kc_num(x)
  return string.format("%.10g", x)
end
