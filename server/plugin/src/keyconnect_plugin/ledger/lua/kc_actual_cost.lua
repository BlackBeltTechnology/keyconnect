-- KEYS: spend, gift_spend, shared_spend
-- ARGV: request_id, usd
-- 1 replaced | 0 unchanged (no settled spend for the request, or already this cost). The provider's actual cost replaces the list price of a settled
-- request in the rolling 7-day spend (and the gift's or the group's shared-provider spend), keeping the settle time
-- (member `<request_id>|<usd>`).
local prefix = ARGV[1] .. "|"
local done = 0
for i = 1, 3 do
  local cursor = "0"
  repeat
    local res = redis.call("ZSCAN", KEYS[i], cursor, "MATCH", prefix .. "*", "COUNT", 1000)
    cursor = res[1]
    local items = res[2]
    for j = 1, #items, 2 do
      local m, score = items[j], items[j + 1]
      if string.sub(m, 1, #prefix) == prefix and m ~= prefix .. ARGV[2] then
        redis.call("ZREM", KEYS[i], m)
        redis.call("ZADD", KEYS[i], score, prefix .. ARGV[2])
        done = 1
      end
    end
  until cursor == "0"
end
return done
