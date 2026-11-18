-- KEYS: pin, account_pins of the pinned account
-- 1 removed | 0 none
local member = string.sub(KEYS[1], 8)
redis.call("ZREM", KEYS[2], member)
return redis.call("DEL", KEYS[1])
