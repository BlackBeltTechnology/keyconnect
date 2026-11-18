-- KEYS: mirror_version, then every key the batch touches
-- ARGV: json_ops = [[op, key, args...], ...] with op in HSET, SADD, SREM, DEL, RPUSH, SET
-- new mirror version. Applied atomically; an op on a key not listed in KEYS or an unknown op aborts the batch.
local allowed = { HSET = true, SADD = true, SREM = true, DEL = true, RPUSH = true, SET = true }
local listed = {}
for i = 2, #KEYS do
  listed[KEYS[i]] = true
end
local ops = cjson.decode(ARGV[1])
for _, op in ipairs(ops) do
  if not allowed[op[1]] then
    return redis.error_reply("kc_mirror_apply: op not allowed: " .. tostring(op[1]))
  end
  if not listed[op[2]] then
    return redis.error_reply("kc_mirror_apply: key not in KEYS: " .. tostring(op[2]))
  end
end
for _, op in ipairs(ops) do
  local args = {}
  for i = 3, #op do
    args[#args + 1] = tostring(op[i])
  end
  redis.call(op[1], op[2], unpack(args))
end
return redis.call("INCR", KEYS[1])
