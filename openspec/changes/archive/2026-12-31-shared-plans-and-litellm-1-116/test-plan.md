# Test plan

Levels: L1 `server/*/tests/unit` (pytest, no stack), L2 `tests/integration` and `tests/conformance` (test slot), gate =
release workflow. The fake provider gets each new usage form, and can have none.

| # | Class | Technique | Level | Disposition | Input | Trigger | Observable |
|---|---|---|---|---|---|---|---|
| 1 | edge | decision table | L1 | automated | Z.ai: 5 h + week, 5 h only, `TIME_LIMIT` only, no reset, `success: false`, HTML, `percentage` 0 / 100 / 101 / "7" | parse | windows `5h`, `7d` with 0..100; tool limit never a window; unreadable gives none |
| 2 | edge | decision table | L1 | automated | Kimi: old `usage` + `limits`, new `usages`, both contradicting, row with only `limit`, malformed counter | parse | higher value per window; bare `limit` is 0%; malformed row skipped |
| 3 | edge | EP + BVA | L1 | automated | Gemini buckets at 1, 0.2, 0, no buckets, no project | parse and poll | 0, 80, 100%; no reading for the last two, snapshots unchanged |
| 4 | state | state | L1 | automated | readings 5 min apart: no reset sent; reset moving; stored reset passed without a drop; usage dropping below the last reading; below an estimate only | `record` | reset kept; kept; new reset, lane usage carried; lanes at 0 and the new percent divided; no reset assumed |
| 5 | error | invariant | L2 | automated | Z.ai plan for all groups, cap 10%, group usage 10% spread over three readings | next request | 429 `keyconnect_no_room`; the other group is served |
| 6 | edge | EP + BVA | L1 | automated | fresh account; lanes with 90,000 / 10,000 tokens, one lane, none; readings +20, +0; two replicas settling while a reading lands | settle, `record` | 18 / 2; all; outside KeyConnect; nothing lost; sum of lanes never above used; header accounts unchanged |
| 6a | error | BVA | L2 | automated | owner limit 50%, reading 49%, one request of 2% finished | next request of a member | not served before the next reading; owner served |
| 7 | state | state | L1 | automated | 5 h + week, then 5 h only; then 5 h with an unreadable week; then unreadable | `record`, 2 h later | week gone; week kept; nothing removed |
| 8 | state | state | L2 | automated | Z.ai, Kimi, Claude plan connected for all groups | first request right after | 200, once per provider; red on 0.5.1 |
| 9 | error | fault injection | L2 | automated | usage endpoint: delay 11 s, 500, refused | connect | connected within 15 s, unknown usage, next reading not before 15 min |
| 10 | state | state | L1 | automated | access token expired, usage unknown, nobody used it for 10 h | runner tick | one refresh, then one reading with the new token; a failed refresh logs and reads nothing |
| 11 | state | state | L1 | automated | plan for all groups turns unknown and known | `usage_flips` | one `account.changed` each |
| 12 | edge | decision table | L1 | automated | every subscription definition | load | has a usage url and format, or the test fails by name |
| 13 | error | decision table | L1 + L2 | automated | Z.ai keys: plan, pay per use with and without balance, mistyped | plan entry | connects; pointer; pointer; "doesn't look like a key" |
| 14 | edge | state | L2 | automated | group with a Z.ai plan and Z.ai API; conversation started on each | the account closes, next turn | never answered by the other one |
| 15 | error | decision table | L1 | automated | OpenAI `insufficient_quota` 429, Z.ai 1113, 402, Anthropic "credit balance is too low" 400, Google per-minute 429, Groq 429 with billing link, 403 "insufficient permissions" | connect | first four: no-credit message; Google and Groq connect; the last: key refused |
| 16 | error | decision table | L2 | automated | only account answers 529, 500, timeout, 429 `insufficient_quota`; two accounts 500 then 529 | request in Responses, Chat, Messages, whole and streamed | provider's status, type and message; last error of two, the second one holding a key that is not shown; valid body of the dialect |
| 17 | error | EP | L1 | automated | provider message with the account's key, `gsk_`, `xai-`, Z.ai key, `org-…`, an email | refusal built | none of them in message, headers or log |
| 18 | edge | BVA | L1 | automated | account A cooling 50 min, B opens in 5 min; overload without cooldown | refusal | `Retry-After: 300`; none |
| 19 | state | state | L1 + L2 | automated | `_custom_strategy` replaced, set to None, router rebuilt | next request | installed again; 503 when it can't be |
| 20 | error | decision table | L1 | automated | 400 texts: invalid signature, must open with thinking, tool id pattern | guard | False, False, LiteLLM's own answer with `caller_messages` passed |
| 21 | edge | decision table | L1 | automated | answers: thinking + narration + text, two and three blocks, redacted + thinking, text between; whole and streamed; with a client tool; with web search in the request, with and without its item | replay over Responses | every block, signature and place on the wire; with web search as LiteLLM does it; built answers equal with and without the guard; red without it |
| 22 | edge | state | L2 | automated | recorded case `gen-s976786155-2`, plus 200 random conversations | faux matrix | green |
| 23 | error | decision table | L2 | automated | `previous_response_id` unknown: chat-only provider with a bare message, with the whole conversation; native Responses provider | request | 400 and no upstream call; answered; passed through |
| 24 | edge | EP | L2 | automated | all write routes of 1.116.0 | classification test | none unclassified; owned ones refused through the edge |
| 25 | edge | EP | gate | automated | every offered provider | sweep | sends in at least one form, or named with "no network" |
| 26 | edge | EP | L1 | automated | digest and Python pin apart | version test | fails and names both |
| 27 | state | state | gate | automated | 0.5.1 install with accounts and root-owned volume | upgrade; restore the upgrade's backup on 0.5.1 | `verify` passes, data unchanged; 0.5.1 runs with its data |
| 28 | state | manual | none | manual-only | a real plan of Z.ai, Kimi or Gemini, if one is available | usage shown | same numbers as the provider's page |
| 29 | error | BVA | L2 | automated | the only account opens in 5, 40, 600 s | request in all three formats | 429 `keyconnect_no_room` within 4 s, nothing sent |
