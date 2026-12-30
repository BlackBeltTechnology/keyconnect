# usage-kpis Specification

## Purpose
Give every signed-in user usage KPIs for their own requests and their group's requests, and admins KPIs for all groups, through a per-user KPI API in keyconnect-api with visibility enforced on the server. KPI data comes from KeyConnect's own `request_events` table and ledger; LiteLLM's spend logs are used only for a cost cross-check. The only place KPIs are shown is the web client's six metrics tabs; there is no separate metrics tool.

## Requirements

### Requirement: Per-user KPI API
`keyconnect-api` SHALL expose a KPI API that returns usage KPIs for an authenticated caller. Every request MUST carry a valid session or token; unauthenticated requests MUST get 401 and no data. The caller's identity MUST come from the validated session or token, and the caller's group and admin role from KeyConnect's membership records (see identity), never from request parameters. KPI reads SHALL answer within p95 < 500 ms for scope group and a 30-day range with 1M `request_events` rows.

#### Scenario: KPI read latency budget
- **WHEN** KPI reads with scope "group" and range 30d run against 1M `request_events` rows
- **THEN** p95 response time is below 500 ms

#### Scenario: Signed-in member reads own KPIs
- **WHEN** a signed-in member requests KPIs with scope "me" for the last 24h
- **THEN** the API returns KPIs computed only from that member's requests in the last 24 hours

#### Scenario: Unauthenticated request
- **WHEN** a request without a valid session or token calls the KPI API
- **THEN** the API responds 401 and returns no usage data

### Requirement: Every request is recorded in request_events
KeyConnect SHALL record every model request in its own Postgres table `request_events`, kept 90 days. Each row SHALL hold person, group at request time, account, source, gift giver, model, input, output and cache read tokens, list-price cost, actual cost when known, an estimate flag, status class, failover flag, sticky flag, TTFT and latency.

#### Scenario: Failed request recorded
- **WHEN** a request fails with a provider 429
- **THEN** `request_events` holds a row for it with status class provider quota and the person, group, account and model

#### Scenario: Rows older than 90 days removed
- **WHEN** a `request_events` row reaches 91 days of age
- **THEN** it is deleted

### Requirement: Request events pass through a bounded Redis stream
The LiteLLM hooks SHALL write each request event to a Redis stream in `redis-kc` bounded to 24 hours, and keyconnect-api SHALL consume the stream into `request_events`. While keyconnect-api is down events SHALL wait in the stream. Events dropped beyond 24 hours SHALL be counted and SHALL raise an operator alert.

#### Scenario: keyconnect-api down for 2 hours
- **WHEN** keyconnect-api is down for 2 hours while 3,000 model requests succeed
- **THEN** after it restarts all 3,000 rows appear in `request_events`

#### Scenario: Stream overflow
- **WHEN** keyconnect-api stays down for 25 hours and 400 events fall outside the 24-hour bound
- **THEN** the 400 dropped events are counted and an operator alert names them

### Requirement: KPI data sources
The KPI API SHALL compute KPIs only from `request_events` and KeyConnect's ledger (window usage, attribution, gifts, cooldowns). LiteLLM's spend logs SHALL be read only for a cost cross-check, with a read-only role on LiteLLM's spend tables only, behind a spend-log contract test in the conformance suite. The KPI API MUST NOT write to LiteLLM's database.

#### Scenario: Read-only access to LiteLLM data
- **WHEN** the KPI API's database role attempts an INSERT into LiteLLM's spend log table
- **THEN** the database rejects it with a permission error

#### Scenario: Request table and ledger combined
- **WHEN** a member requests Accounts KPIs
- **THEN** request counts come from `request_events` and window usage with its split comes from KeyConnect's ledger

#### Scenario: Spend log shape changes on a LiteLLM bump
- **WHEN** a new LiteLLM version renames a spend log column the cost cross-check reads
- **THEN** the spend-log contract test fails in the conformance suite and the bump is not merged

### Requirement: Scope is enforced on the server
The KPI API SHALL accept the scopes "me", "group" and "all". "me" MUST cover only the caller's own requests and own accounts. "group" MUST cover the caller's group: its accounts and people. "all" and a group filter MUST be honoured only for the `keyconnect-admin` role; a member asking for "all" or naming another group MUST get 403 and no data.

#### Scenario: Member asks for all groups
- **WHEN** a member of group "platform" requests scope "all"
- **THEN** the API returns 403 and no data from any group

#### Scenario: Member names another group
- **WHEN** a member of group "platform" requests scope "group" with a group filter of "research"
- **THEN** the API returns 403 and no usage, people or accounts from "research"

#### Scenario: Admin filters one group
- **WHEN** an admin requests scope "all" with group filter "research"
- **THEN** the API returns KPIs computed only from requests recorded with group "research"

#### Scenario: Admin without a group
- **WHEN** an admin in no group requests scope "me" or "group"
- **THEN** the API returns no data with the message "You have no group"
- **AND** scope "all" returns KPIs for every group

### Requirement: Requests count for the group at request time
Group KPIs SHALL attribute each request to the group recorded in `request_events` when it was made, not to the person's current group.

#### Scenario: Member moved to another group
- **WHEN** Ana made 50 requests in "platform", was moved to "data" and then made 10 requests
- **THEN** scope "group" for "data" counts 10 of Ana's requests and scope "group" for "platform" still counts the 50

### Requirement: Time ranges and buckets
The KPI API SHALL support the time ranges 1h, 24h, 7d and 30d with buckets of 1 minute for 1h, 15 minutes for 24h, 1 hour for 7d and 1 day for 30d. Buckets SHALL be aligned to UTC and half-open [start, end), and a request SHALL be placed by its start time, and a partial first or last bucket SHALL be marked partial. An unsupported range MUST be rejected with 400.

#### Scenario: Seven day range
- **WHEN** a user requests the Overview KPIs for range 7d at 14:20 UTC
- **THEN** the series has 169 hourly buckets starting at 14:00 UTC seven days earlier
- **AND** the first and the last bucket are marked partial

#### Scenario: Thirty day range uses UTC days
- **WHEN** a user requests range 30d
- **THEN** each daily bucket runs from 00:00 to 24:00 UTC

#### Scenario: One hour range
- **WHEN** a user requests the Overview KPIs for range 1h at exactly 09:00 UTC
- **THEN** the series covers 08:00 to 09:00 UTC in 60 one-minute buckets with none marked partial

#### Scenario: Unsupported range
- **WHEN** a user requests range 90d
- **THEN** the API responds 400 naming the supported ranges 1h, 24h, 7d and 30d

#### Scenario: Request spanning a bucket edge
- **WHEN** a request starts at 08:59:50 UTC and ends at 09:00:20 UTC and the user requests range 1h
- **THEN** the request is counted in the 08:59 bucket and not in the 09:00 bucket

### Requirement: Overview KPIs
For the chosen scope and range the API SHALL return request count, success rate, total tokens, prompt cache share (cache_read / (input + cache_read) tokens), cost at list price with the change versus the previous period of equal length, time to first token p50 and p95, requests and cost over time, top models by requests and, for group and all scopes, top people by cost. A value with a zero denominator (such as cost change versus a $0 period) SHALL be null, shown as "-".

#### Scenario: Overview for a group
- **WHEN** a member requests Overview KPIs with scope "group" for 24h
- **THEN** the response includes requests, success rate, tokens, prompt cache share, cost at list price with change versus the previous 24h, TTFT p50 and p95, top models and top people by cost

#### Scenario: No top people for scope me
- **WHEN** a user requests Overview KPIs with scope "me"
- **THEN** the response contains no top people list

#### Scenario: Prompt cache share
- **WHEN** requests in range used 600 input tokens and 400 cache read tokens
- **THEN** the prompt cache share is 40%

#### Scenario: Previous period cost was zero
- **WHEN** the previous 24h cost $0 and the current 24h cost $5
- **THEN** the cost change is null and shown as "-"

### Requirement: Cost and token KPIs at list price
The API SHALL report cost, input tokens, output tokens, cache read tokens and cache hit rate (share of requests with cache_read > 0), tokens by model over time, cost by provider and a per-model table (requests, input, output, cache read, cost). Cost MUST be computed at provider list price from the served model catalog, including requests served by subscription accounts.

#### Scenario: Subscription use is priced
- **WHEN** a user sent 1M input tokens to a Claude model through a Claude Max subscription account
- **THEN** the cost KPI counts those tokens at the model's list price per input token

#### Scenario: Cache hit rate counts requests
- **WHEN** 4 of 10 requests in range had cache_read > 0
- **THEN** the cache hit rate is 40%

### Requirement: Unknown model prices are estimates
Cost for a model without a known price MUST use the price of the highest-priced sibling model of the same provider family, recorded in `request_events` by the success hook and flagged as an estimate. If the family has no priced model, the highest price across all families SHALL be used, flagged as an estimate; the model stays routable and counts in cost totals.

#### Scenario: Unknown model price
- **WHEN** usage includes an Anthropic model with no price in any catalog source and the highest-priced Anthropic model costs $15 per 1M input tokens
- **THEN** its input cost is computed at $15 per 1M tokens and flagged as an estimate

#### Scenario: No priced sibling
- **WHEN** usage includes a model of a new provider family with no priced model and the highest input price across all families is $75 per 1M tokens
- **THEN** its input cost is computed at $75 per 1M tokens, flagged as an estimate and included in cost totals

### Requirement: Performance KPIs
The API SHALL report end-to-end latency p50 and p95, time to first token p50 and p95, output speed p50 in tokens per second (output_tokens / (latency - TTFT) for streaming, output_tokens / latency for non-streaming requests), latency and time to first token over time (p50 and p95 per bucket, empty buckets null), and a per-model table with first token p50 and p95, latency p50 and output speed.

#### Scenario: Per-model performance
- **WHEN** a user requests Performance KPIs for 24h
- **THEN** each model used in that range has a row with first token p50, first token p95, latency p50 and output speed in tok/s

#### Scenario: Streaming output speed
- **WHEN** a streaming request produced 500 output tokens with latency 6 s and TTFT 1 s
- **THEN** its output speed is 100 tok/s

### Requirement: Reliability KPIs
The API SHALL report success rate, error count, failover count, sticky routing hit rate (share of pinned-conversation turns that kept their pinned account), the number of accounts in cooldown for any cause (provider 429, 5xx or timeout), the sticky routing hit rate over time (null in buckets without pinned turns), and errors over time split by class: provider quota (429), KeyConnect no room (`keyconnect_no_room` 429), key limit (LiteLLM key limit 429), overloaded and request (4xx).

#### Scenario: Sticky hit rate counts kept pins
- **WHEN** 100 turns in range belonged to pinned conversations and 92 of them stayed on their pinned account
- **THEN** the API reports a sticky routing hit rate of 92%

#### Scenario: Zero denominators are null
- **WHEN** a scope has 0 requests and 0 pinned turns in range
- **THEN** success rate and sticky routing hit rate are null and shown as "-"

#### Scenario: Cooldown count covers every cause
- **WHEN** one account in scope is in cooldown after a provider 429 and another after a provider 503
- **THEN** the API reports 2 cooldowns

#### Scenario: KeyConnect 429 counted separately
- **WHEN** 5 requests in range got a provider 429, 3 got a KeyConnect `keyconnect_no_room` 429 and 2 got a LiteLLM key limit 429
- **THEN** the API reports 5 provider quota errors, 3 no room errors and 2 key limit errors as separate classes

### Requirement: Failover requests count as successes
When the gateway retry spike passes, a request that failed on one account and succeeded on another before the first byte reached the client SHALL count as a success with a failover flag, and SHALL NOT count as an error. Without gateway retry, the failover count SHALL always be 0 and the Performance page SHALL hide it.

#### Scenario: Failovers are counted
- **WHEN** 41 requests in range hit an upstream error and 37 of them succeeded on another account
- **THEN** the API reports 4 errors and 37 successes flagged as failover

#### Scenario: No gateway retry
- **WHEN** the retry spike failed, so upstream errors go to the client, and 41 requests in range hit an upstream error
- **THEN** the API reports 41 errors and a failover count of 0, and the Performance page shows no failover count

### Requirement: Account quota KPIs
For each account in scope the API SHALL return the account and provider names, owner, plan, status, every quota window with used percent, the split of that use between owner, gifts, group and outside KeyConnect, and the reset time; for dollar-plan accounts the rolling 7-day spend against the weekly budget. It SHALL return list-price value used this month beside the monthly fee when known (detected plan price or owner's plan fee); with an unknown fee, no value against fee line.

#### Scenario: Window split
- **WHEN** a member requests Accounts KPIs for their Claude Max account whose 5h window is 72% used
- **THEN** the response shows 72% used for the 5h window, split into owner, gifts, group and outside KeyConnect percentages, with the reset time

#### Scenario: Estimates above the header total
- **WHEN** a window's header shows 60% used and KeyConnect's per-request estimates add up to 66%
- **THEN** the estimates are scaled down to 60% in total and outside KeyConnect is 0%

#### Scenario: Usage unknown
- **WHEN** an account's usage snapshot is older than the freshness bound defined in quota
- **THEN** the window is reported as unknown with "Usage unknown, shared use paused" instead of a percentage

#### Scenario: Value against the fee
- **WHEN** a subscription account with a $200 monthly fee served requests worth $612 at list price this month
- **THEN** the response reports value this month $612 for the $200 fee

#### Scenario: Unknown fee
- **WHEN** the account's plan is unknown and the owner set no plan fee
- **THEN** the response carries no value against fee line for that account

#### Scenario: Dollar-plan account
- **WHEN** the account is a pay-per-token key with a $150 weekly budget and $90 spent in the rolling 7 days, owner included
- **THEN** the response reports $90 of $150 for the rolling 7 days and marks the value column as metered

### Requirement: Accounts in each scope
Accounts KPIs with scope "me" MUST include only the caller's own accounts. Scope "group" MUST add every account of the caller's group. Scope "all" MUST include every account on the server and is admin only.

#### Scenario: Scope me excludes group accounts
- **WHEN** member Ana of "platform" owns 1 account, "platform" has 4 accounts in total and Ana requests Accounts KPIs with scope "me"
- **THEN** the response contains only Ana's 1 account

#### Scenario: Scope group includes group accounts
- **WHEN** Ana requests Accounts KPIs with scope "group"
- **THEN** the response contains all 4 accounts of "platform"

### Requirement: People KPIs
For scope "group" (and "all" for admins) the API SHALL return one row per current member of the scoped group(s) with requests, tokens, cost, number of own accounts, the share of their list-price cost served by other people's accounts ("used from others"), the last sign-in and whether the member ever signed in. For scope "me" the People KPIs MUST NOT be returned.

#### Scenario: People in my group
- **WHEN** a member of "platform" requests People KPIs with scope "group"
- **THEN** the response lists only members of "platform" with requests, tokens, cost, own accounts, used from others, last sign-in and signed-in flag

#### Scenario: Used from others by cost
- **WHEN** Ana's usage cost $10 at list price and $4 of it was served by other people's accounts
- **THEN** Ana's used from others is 40%

#### Scenario: People with scope me
- **WHEN** a user requests People KPIs with scope "me"
- **THEN** the API returns no person rows and indicates that a group scope is required

### Requirement: People lists every member
People KPIs SHALL list every active home member of the scoped group(s) from KeyConnect's membership records (see identity), including members without requests in the range (a zero row: requests, tokens, cost and used from others 0) and members who never used KeyConnect since joining (last sign-in null). Rows SHALL be sorted by cost, then requests, descending, then by name. A person removed from the group SHALL no longer be listed; their requests stay attributed to the group they were made in.

#### Scenario: Member without requests in the range
- **WHEN** "platform" has members Ana (10 requests in the range) and Ben (none)
- **THEN** the response lists Ana first and Ben with requests 0, tokens 0, cost 0 and used from others 0

#### Scenario: Member who never signed in
- **WHEN** a realm admin adds Bob to "platform" and Bob has not signed in since
- **THEN** People for "platform" lists Bob with a zero row, signed in false and last sign-in null
- **AND** no API key or LiteLLM user is created for Bob

#### Scenario: Member removed from the group
- **WHEN** Ben made 4 requests in "platform" and is then removed from "platform" in the plugin
- **THEN** People for "platform" no longer lists Ben
- **AND** the Overview for "platform" still counts Ben's 4 requests

### Requirement: Usage attribution by source
Every successful request SHALL be attributed in `request_events` to the person who made it and to the source that served it: the person's own account, a gift (with the giver), or the group's spare tokens. KPIs and the "used from others" figure MUST be computed from this attribution. How window percent is estimated per request is defined in quota.

#### Scenario: Request served by a gift
- **WHEN** a member's request is served from a gift on another member's account
- **THEN** the request counts in the member's KPIs as used from others and in the account's window split as gifts

### Requirement: Metrics are shown only in the web client tabs
KPIs SHALL be shown to members and admins only in the web client's four metrics pages Usage (`/metrics`), Performance, Accounts and People, served by keyconnect-api (rendering is defined in web-frontend). Admins SHALL additionally get the "All groups" scope. KeyConnect SHALL ship no separate metrics tool; admins see traffic, spend and request logs in the LiteLLM admin site (see litellm-admin).

#### Scenario: Member opens metrics
- **WHEN** a signed-in member opens `/metrics`
- **THEN** keyconnect-api serves the Usage page with scopes "Me" and "My group"
- **AND** the page offers no link to another metrics tool

#### Scenario: Admin opens metrics
- **WHEN** an admin opens `/metrics`
- **THEN** the scope control also offers "All groups"

### Requirement: Model insight data is fetched daily and cached
keyconnect-api SHALL fetch Artificial Analysis `GET /api/v2/language/models` once a day with one shared key, cache the result, and serve the cached copy to clients. A failed fetch SHALL keep the last cached copy and SHALL be retried at most once per hour until it succeeds. The data SHALL be display only and never used for routing, pricing or quota.

#### Scenario: Daily fetch
- **WHEN** 24 hours have passed since the last successful fetch
- **THEN** keyconnect-api makes one request to Artificial Analysis and replaces the cache

#### Scenario: Fetch fails
- **WHEN** the daily fetch returns HTTP 500
- **THEN** clients keep receiving the previous cached data
- **AND** the next attempt is made no sooner than 1 hour later

### Requirement: Model insight ids are mapped, never guessed
keyconnect-api SHALL map Artificial Analysis model ids to KeyConnect model ids by an explicit mapping. An Artificial Analysis model without a mapping SHALL be flagged as unmatched and not shown beside any KeyConnect model.

#### Scenario: Unmatched model
- **WHEN** Artificial Analysis returns a model id with no mapping
- **THEN** the model is listed as unmatched in the server log and shown for no KeyConnect model

### Requirement: Model insight is shown with attribution to members and admins
Members and admins SHALL see model insight (intelligence index, median speed, median time to first token, prices) in the Performance tab, for the models used in the range, with the attribution text "Data from Artificial Analysis" linking to its site. The Performance tab SHALL show, next to each model, the caller's remaining quota: the caller's room on the accounts serving that model, one figure per account in that account's unit.

#### Scenario: Insight beside a usable model
- **WHEN** a member opens the Performance tab and a model used in the range has mapped insight data
- **THEN** the intelligence index, median speed and median time to first token are shown for that model with "Data from Artificial Analysis"

#### Scenario: Remaining quota for a model
- **WHEN** a member has 30% room on the one Claude Max account serving `anthropic/claude-sonnet-4-5`
- **THEN** the Performance tab shows 30% remaining quota next to that model

#### Scenario: Several serving accounts
- **WHEN** a member has 30% room on one account and 10% on another, both serving the same model
- **THEN** the Performance tab shows two figures, 30% and 10%, one per account

### Requirement: Empty results
When no requests exist in the chosen scope and range the API SHALL return zero counts and empty series with a success status, not an error.

#### Scenario: Nothing in the last hour
- **WHEN** a user with no requests in the last hour requests Overview KPIs for 1h
- **THEN** the API returns 200 with zero requests and empty series

### Requirement: Usage KPIs filtered by model
`GET /api/web/kpi/usage` SHALL return, for a scope, a range and optional lists of models and people: totals, the same totals for the
period before, a time series per chosen model, totals per source, requests per hour, and a row for every model in
the range, chosen or not, so the page can offer the others. Scope rules, access checks and the time budget SHALL be those of the other KPI routes.

#### Scenario: Two models chosen
- **WHEN** Ana asks for scope "group", range 7d and models `anthropic/claude-sonnet-4-5` and `openai/gpt-5.1`
- **THEN** every total, series and source counts only these two models, and the rows still list all models of the 7 days

#### Scenario: Compared with the period before
- **WHEN** the range is 24h
- **THEN** `previous` holds the totals of the 24 hours before it for the same scope and models

#### Scenario: Another group
- **WHEN** a member of "platform" asks for group "design"
- **THEN** the answer is 403 and holds no numbers

### Requirement: Sources add up to the totals
The totals per source SHALL always hold own, gift and spare, and every other source once it has requests (`shared`, `none` for a
refusal), so their sum equals the totals.

#### Scenario: Shared provider and refusal
- **WHEN** one request was answered by a provider shared with all groups and one was refused
- **THEN** `sources` has them under `shared` and `none`, and the sum of all sources equals `totals`

### Requirement: Performance per model over time
`GET /api/web/kpi/performance` SHALL also return, for the five models of the filtered scope that cost most, the median
latency, time to first token and output speed per bucket, null where a model had no successful request.

#### Scenario: Two models in one hour
- **WHEN** in one bucket model A answered in 1, 2 and 3 seconds and model B once in 9 seconds
- **THEN** that bucket holds 2 seconds for A and 9 seconds for B

### Requirement: Model and people filters on every KPI route
Every tab route of the KPI API SHALL accept `models` and `people` (ids separated by commas, at most 50 each; empty = all) and count only
requests that match both. The filters MUST only narrow the scope, never widen it; scope "me" ignores `people`. Accounts are matched by
owner and by the models they can answer. `GET /api/web/kpi/filters` SHALL return the choices for a scope and range: the models used,
and the members plus former members with requests.

#### Scenario: A person outside the scope
- **WHEN** Ana asks for scope "group" and names a person of another group in `people`
- **THEN** the answer counts no request of that person

#### Scenario: Speed of one person
- **WHEN** Ana filters Performance by Ben for 30 days
- **THEN** latency, first token, speed and errors count only Ben's requests

#### Scenario: Too many choices
- **WHEN** a request names 51 models
- **THEN** the answer is 400
