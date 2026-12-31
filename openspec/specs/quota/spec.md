# quota Specification

## Purpose
Observe each account's real usage and decide, before every request, whether an account in the caller's group may serve it: the owner is never refused by the gate and goes first, others share only what the owner allows, and leftovers the owner opts to give away are not lost at the reset.

## Requirements

### Requirement: Plan types
Every account SHALL have exactly one plan type: `subscription_window`, `subscription_requests`, `metered`, `prepaid`, `rate_limited` or `unlimited`. The plan type SHALL decide the unit of the limit and of gifts as defined in the following requirements. An account whose provider has neither a usage endpoint nor rate-limit response headers SHALL be `rate_limited` and MUST NOT be window-gated.

#### Scenario: Plan type stored
- **WHEN** a Claude Max account is connected
- **THEN** its plan type is `subscription_window`

#### Scenario: Pay-per-token key
- **WHEN** a pay-per-token OpenAI key is connected
- **THEN** its plan type is `metered`

#### Scenario: Provider without usage data
- **WHEN** an account is connected for a provider whose definition has no usage endpoint and whose responses carry no rate-limit headers
- **THEN** its plan type is `rate_limited`, sharing is on or off by concurrency, and no window snapshot is ever required to serve others

### Requirement: Sharing features per plan type
Percent plans (`subscription_window`, `subscription_requests`) SHALL have a limit, the taper, leftovers and gifts. Dollar plans (`metered`, `prepaid`) SHALL have a limit and gifts but no taper and no leftovers. `rate_limited` and `unlimited` plans SHALL have sharing on or off only, with no limit, taper, leftovers or gifts. The server MUST reject a setting the plan type does not have.

#### Scenario: Leftovers on a dollar plan
- **WHEN** a client turns on "Give away what I won't use" for a `metered` account
- **THEN** the server rejects it and the stored settings are unchanged

#### Scenario: Limit on an unlimited plan
- **WHEN** a client submits a limit of 60% for an `unlimited` account
- **THEN** the server rejects it

### Requirement: Window plans count percent per window
For `subscription_window` accounts the limit and gifts SHALL be percent of each provider window, and each window SHALL be gated separately.

#### Scenario: Subscription counted in percent
- **WHEN** a Claude Max account reports 46% of its 5-hour window used
- **THEN** its usage for sharing decisions in that window is 46%

### Requirement: Request plans count percent of the allowance
For `subscription_requests` accounts (GitHub Copilot) the limit and gifts SHALL be percent of the monthly request allowance, and each request SHALL count with the model's request multiplier. Multipliers SHALL be read from the provider definition, which is versioned data (see `subscription-accounts`). A model with no multiplier there SHALL count at the definition's highest multiplier, marked as an estimate and logged.

#### Scenario: Multiplier applied
- **WHEN** a Copilot account has a 300-request monthly allowance and a request uses a model whose multiplier in the provider definition is 3
- **THEN** the request counts as 1% of the allowance

#### Scenario: Multiplier updated with the definition
- **WHEN** a server update changes that model's multiplier in the Copilot provider definition from 3 to 1
- **THEN** later requests on that model count as 1 request of the 300, about 0.33% of the allowance

#### Scenario: Model without a multiplier
- **WHEN** a Copilot request uses a model the provider definition lists no multiplier for and the highest multiplier in the definition is 10
- **THEN** the request counts as 10 requests of the 300, marked as an estimate, and a log line names the model

### Requirement: Dollar plans gate total spend against a weekly budget
For `metered` and `prepaid` accounts the limit SHALL be a percent of the weekly budget in dollars the owner set at connect. Others SHALL be served only while the account's spend in the rolling 7 days (counted as in the list price rule below), the owner's included, plus in-flight reservations, plus unused gift reservations, plus this request's reservation stays at or below the limit percent of the budget. The success hook SHALL add each cost to that spend in `redis-kc`.

#### Scenario: Under the dollar limit
- **WHEN** a key has a $50.00 weekly budget and limit 40% ($20.00), Ben (owner) spent $12.00 and others $7.00 in the last 7 days with no gifts and nothing in flight, and Priya's reservation is $0.60
- **THEN** the key may serve Priya's request ($19.60 of $20.00)

#### Scenario: Over the dollar limit
- **WHEN** the same key's total spend in the last 7 days is $19.50 with no gifts and nothing in flight and Priya's reservation is $0.60
- **THEN** the key does not serve Priya's request ($20.10 is above $20.00)

#### Scenario: Gift reservation counts
- **WHEN** the same key's spend in the last 7 days is $15.00, Tomás has a $10.00 every week gift on it of which he spent $5.00 in the last 7 days (so $5.00 stays reserved), nothing is in flight and Priya's reservation is $0.60
- **THEN** the key does not serve Priya's request ($15.00 + $5.00 + $0.60 = $20.60 is above $20.00)
- **AND** Tomás's request within his gift is served by it

#### Scenario: Owner spent the whole limit
- **WHEN** Ben alone spent $20.00 on the same key in the last 7 days
- **THEN** the key does not serve Priya's request
- **AND** Ben's own request is served by it

### Requirement: Dollar gating uses list price in flight
The gate SHALL count in-flight reservations and requests without a known actual cost at list price. Settled spend SHALL use the actual cost once the provider reports it. Each request's row in the `request_events` table (see `gateway-runtime`) SHALL hold the list-price cost and the actual cost when known.

#### Scenario: Cached input costs less than list
- **WHEN** a request costs $0.40 at list price and the provider reports an actual cost of $0.25
- **THEN** the gate counts $0.40 while the request is in flight and $0.25 toward the rolling 7-day spend in the ledger once the actual cost is known
- **AND** the request's `request_events` row holds the actual cost $0.25 beside the list price $0.40

#### Scenario: Actual cost not yet known
- **WHEN** a finished request costs $0.40 at list price and the provider has not reported its actual cost
- **THEN** the gate counts $0.40 toward the rolling 7-day spend until the actual cost arrives

### Requirement: Rate-limited and unlimited plans share by concurrency
For `rate_limited` and `unlimited` accounts one slot of the account's parallel-request limit (provider definition) SHALL be held for the owner, and others SHALL get an equal split, rounded down per person, of the remaining slots among active people other than the owner. The owner's in-flight requests beyond the held slot SHALL reduce the slots to split. A person is active after a request on the account in the last 15 minutes. The key limit of 8 parallel requests (see `identity`) applies on top.

#### Scenario: Concurrency split
- **WHEN** a `rate_limited` account with sharing on allows 7 parallel requests and 3 people other than the owner are active on it
- **THEN** 1 slot is held for the owner and each of the 3 has at most 2 requests in flight on it

#### Scenario: Owner slot held
- **WHEN** others have 6 requests in flight on that account and Ben (owner) sends a request
- **THEN** Ben's request is served by the held slot

#### Scenario: Key limit on top
- **WHEN** an `unlimited` account allows 20 parallel requests, Priya is the only active person other than the owner, and she sends 10 parallel requests with one key
- **THEN** her split is 19 slots but LiteLLM rejects her 9th and 10th requests with the key's limit of 8

#### Scenario: Uneven split
- **WHEN** a `rate_limited` account allows 7 parallel requests and 4 people other than the owner are active
- **THEN** each of them has at most 1 request in flight on it (6 slots split by 4, rounded down)

#### Scenario: Owner uses more slots
- **WHEN** the same 7-slot account has 3 people other than the owner active and Ben (owner) has 3 requests in flight
- **THEN** 4 slots remain for others and each of the 3 has at most 1 request in flight on it

### Requirement: Window snapshots from headers and usage endpoints
For each account window the system SHALL keep a snapshot of window, used percent, reset time and source, updated passively from the provider's rate-limit response headers on every successful call and actively from the provider's usage endpoint. The reset time SHALL be shown as "New tokens in {time}".

#### Scenario: Passive update from a response
- **WHEN** a Claude response carries rate-limit headers showing the 5-hour window at 52%
- **THEN** that account's 5-hour snapshot becomes 52% with source "headers" and the reset time from the headers

#### Scenario: Active update
- **WHEN** an account has no traffic and its usage endpoint reports the weekly window at 62%
- **THEN** that account's weekly snapshot becomes 62% with source "usage endpoint"

#### Scenario: Long reset
- **WHEN** a Copilot monthly window reports a reset 9 days away
- **THEN** the account stays at its reported usage until then and shows "New tokens in 9 days"

### Requirement: Stale usage closes the account to others
A window snapshot older than the smaller of 2 window lengths and 2 hours, or a window with no snapshot yet, SHALL count as unknown. An account with an unknown window MUST NOT serve anyone but its owner, gift receivers included, until a fresh snapshot arrives. The owner SHALL still be served and SHALL see "Usage unknown, shared use paused".

#### Scenario: Stale 5-hour window
- **WHEN** a shared Claude account's 5-hour snapshot was last updated 2 hours 10 minutes ago (bound: the smaller of 10 hours and 2 hours)
- **THEN** Priya's request is not served by it and Ben's own request is
- **AND** Ben's row shows "Usage unknown, shared use paused"

#### Scenario: Monthly window uses the 2-hour bound
- **WHEN** a shared Copilot account's monthly snapshot was last updated 3 hours ago
- **THEN** its usage is unknown and others are not served by it

#### Scenario: Short window uses 2 window lengths
- **WHEN** a provider window lasts 45 minutes and its snapshot was last updated 95 minutes ago
- **THEN** its usage is unknown (bound: the smaller of 90 minutes and 2 hours)

#### Scenario: New account without a snapshot
- **WHEN** Ben turns on sharing for a new account that has served no request and has no usage endpoint reading yet
- **THEN** others are not served by it until its first snapshot arrives

### Requirement: Usage endpoints polled every 15 minutes
KeyConnect SHALL poll the usage endpoint of every active account whose provider has one every 15 minutes plus a stable per-account jitter of up to 5 minutes, never more than once in 15 minutes. A new account SHALL be read once right after it connects; a failed or slow (10 s) reading MUST NOT undo the connect. An expired token SHALL be refreshed before a reading. While someone waits for an account (its unknown usage keeps them from being served), it SHALL be polled once its last poll is 15 minutes old, without the jitter; an account shared with all groups counts as waited for. An account without a usage endpoint SHALL stay closed to others until the owner's next request refreshes the snapshot.

#### Scenario: Polling while Priya waits
- **WHEN** Ben's idle Claude account has a stale 5-hour snapshot and Priya's requests skip it
- **THEN** KeyConnect reads its usage endpoint every 15 minutes and Priya is served once a fresh snapshot leaves room

#### Scenario: Idle account nobody waits for
- **WHEN** Ana's Claude account is not shared, has a fresh snapshot and serves no request for 2 hours
- **THEN** KeyConnect reads its usage endpoint every 15 minutes plus the account's jitter (at most 9 reads in the 2 hours), never twice within 15 minutes

#### Scenario: Plan shared with all groups answers at once
- **WHEN** a realm admin connects a Claude plan for all groups and its usage endpoint answers
- **THEN** a member's first request right after it is served by that plan

#### Scenario: Usage endpoint down while connecting
- **WHEN** the usage endpoint does not answer within 10 seconds of the connect
- **THEN** the account is connected with unknown usage and is read again after 15 minutes

### Requirement: Usage polls are not use
Accounts that need a login (any status but active) MUST NOT be polled. A usage poll MUST NOT count as use: it is no request in the KPIs and does not mark the account's token in use for refresh timing.

#### Scenario: Poll of an idle account
- **WHEN** KeyConnect reads the usage endpoint of Ana's idle Claude account
- **THEN** Ana's KPIs show no request and the account's token is not treated as in use

#### Scenario: Account needing login
- **WHEN** Ben's Claude account needs a new login
- **THEN** its usage endpoint is not read until he signs in again

#### Scenario: No usage endpoint
- **WHEN** an idle account whose provider has no usage endpoint but sends rate-limit headers has a stale snapshot and Priya is waiting
- **THEN** it stays closed to Priya until Ben's next request refreshes the snapshot

### Requirement: Per-request window cost attribution
For each request the system SHALL estimate its cost in window percent as the request's tokens weighted by model price divided by the account's observed weighted tokens per percent from the last header deltas, at least 0, and SHALL attribute it to the person and source (see `usage-kpis`). With no observed rate yet the estimate SHALL be the default reservation of 0.5%. A header delta of 0% or below (a window reset) SHALL be ignored and the previous observed rate kept.

#### Scenario: Estimate from observed rate
- **WHEN** a request uses 40,000 price-weighted tokens and the account's last header deltas show 20,000 price-weighted tokens per percent
- **THEN** the request is attributed 2% of the window

#### Scenario: No observed rate yet
- **WHEN** the first request on a newly connected account finishes before any header delta exists
- **THEN** the request is attributed 0.5% of the window

#### Scenario: Zero delta ignored
- **WHEN** the observed rate is 20,000 price-weighted tokens per percent and the next response's headers show the same used percent as the previous one
- **THEN** the observed rate stays 20,000 per percent

#### Scenario: Window reset delta ignored
- **WHEN** the observed rate is 20,000 per percent and the next headers show 3% after 70% because the window reset
- **THEN** the observed rate stays 20,000 per percent

### Requirement: Attribution reconciled to provider totals
Each window the system SHALL reconcile the per-request estimates to the provider's header total and SHALL put the difference in an "outside KeyConnect" bucket shown in the window split. When the estimates exceed the header total they SHALL be scaled down proportionally and the bucket SHALL be 0.

#### Scenario: Use outside KeyConnect
- **WHEN** a window ends at 72% by the provider's headers and requests through KeyConnect were estimated at 65%
- **THEN** the window split shows 7% as "outside KeyConnect"

#### Scenario: Estimates above the total
- **WHEN** a window ends at 60% by the provider's headers, requests through KeyConnect were estimated at 75%, and Priya's estimates sum to 15%
- **THEN** every estimate is scaled by 0.8, Priya's share becomes 12% and "outside KeyConnect" is 0%

### Requirement: Owner is never refused by the gate
Requests from an account's owner MUST NOT be rejected by the sharing gate; the owner can use the account up to 100% of every window. The owner's requests SHALL reserve like any other. When a window's room (100% minus usage minus in-flight reservations) is less than twice a request's reservation, only the owner's request SHALL take it.

#### Scenario: Owner above the limit
- **WHEN** Ben's account limit is 60% and the window is at 75%
- **THEN** Ben's own request is served by that account

#### Scenario: Last room kept for the owner
- **WHEN** Ben's account is at 99.4% with no reservations and 6 minutes left, leftovers are on with Ben's maximum pace at 1% per hour (others allowed up to 99.9%), and Priya alone sends a request with a 0.5% reservation
- **THEN** the room of 0.6% is less than 1.0%, so Priya's request goes to the next source in her queue

#### Scenario: Owner goes first for the last room
- **WHEN** the same account is in the same state and Ben and Priya each send a request with a 0.5% reservation at the same moment
- **THEN** Ben's request is served by the account
- **AND** Priya's request goes to the next source in her queue

### Requirement: Who the gate may serve
The gate SHALL serve requests from the caller's own home group (see `identity`), and from another group's account only for a gift the caller received from it (ask-only groups). With sharing on it SHALL serve the owner, gift receivers within their gift and others within the limit or the leftovers. With sharing off it SHALL serve only the owner and receivers of active gifts.

#### Scenario: Sharing off
- **WHEN** "GLM Coding Plan" has sharing off and Tomás has an active 10% gift on it
- **THEN** Ben (owner) and Tomás are served by it
- **AND** Priya, without a gift, is not

#### Scenario: Other group has room
- **WHEN** every account in the caller's group is closed and an account in another group has room, with no gift to the caller
- **THEN** the request is not served by the other group's account

#### Scenario: Gift from an ask-only group
- **WHEN** Kenji of "design" gives Ana (home "platform", ask-only "design") 10% of "GPT Team"
- **THEN** Ana's requests are served by "GPT Team" within her 10% and never beyond it through the group's limit or leftovers

### Requirement: Limit gate for others
Others SHALL be served from the limit headroom only while window usage plus all in-flight reservations, the owner's included, plus unused gift reservations plus this request's reservation stays at or below the owner's limit ("Don't let others go over N%"). The gate SHALL read total window usage, not per-person usage. Turns of a pinned conversation follow the pinned conversation rule below instead.

#### Scenario: Below the limit
- **WHEN** an account shared with limit 60% is at 30%, with no gifts or reservations, and Priya (not the owner) sends a request with a 0.5% reservation
- **THEN** the account may serve it

#### Scenario: At the limit
- **WHEN** the same account reaches 60% and leftovers are off
- **THEN** only the owner's requests are served by it

### Requirement: In-flight reservations
Every request, the owner's included, SHALL reserve its estimate (see below) in `redis-kc`, in the unit of the candidate account the routing strategy picked, before it is sent. Reservations SHALL be keyed by request id and account, so repeated strategy calls reserve once. The reservation SHALL be settled with the attributed cost after the response. For new conversations, overshoot above the allowed level MUST stay at or below 2 percentage points of the window.

#### Scenario: Default reservation
- **WHEN** Priya sends her first request on a model
- **THEN** 0.5% of the window is reserved for it until the response settles

#### Scenario: Owner reserves too
- **WHEN** Ben sends his first request on a model to his own account
- **THEN** 0.5% of the window is reserved for it and counts in the gate for others until the response settles

#### Scenario: Strategy called twice
- **WHEN** LiteLLM calls the routing strategy twice for the same request id and both calls pick the same account with a 0.5% estimate
- **THEN** the ledger holds one 0.5% reservation for that request

#### Scenario: Twenty parallel requests
- **WHEN** an account with limit 60% and leftovers on has a leftover level of 85%, is at 83% with no gifts or reservations, and Priya, Kenji, Tomás and Ana (none the owner, all active) each start 5 parallel new conversations with 0.5% reservations
- **THEN** each person's share of the 2% leftovers is 0.5%, so 4 requests (one per person) are served by the account and 16 go to the next source in each queue
- **AND** after all responses settle the window is at or below 87%

### Requirement: One reservation per request and account
A reservation SHALL be keyed by request id and account. When the routing strategy runs again for the same request and picks a different account, the reservation on the account it left SHALL be released.

#### Scenario: Strategy picks another account
- **WHEN** a request reserved 0.5% on account A, A failed and the strategy runs again for the same request id and picks account B
- **THEN** the ledger holds one reservation for that request, on account B, and none on account A

### Requirement: Reservation estimate per account
The reservation estimate SHALL be per caller, model and account: the median price-weighted tokens of the caller's last 20 requests on that model divided by the account's observed price-weighted tokens per percent (as in the cost attribution). With no history or no observed rate it SHALL be 0.5% of the window. On dollar plans it SHALL be the median list-price cost of those requests, or 0.5% of the weekly budget with no history.

#### Scenario: Same caller on two plan sizes
- **WHEN** Priya's median over her last 20 requests on a model is 30,000 price-weighted tokens, a Claude Pro account observes 10,000 per percent and a Claude Max 20x account observes 200,000 per percent
- **THEN** her request reserves 3% if the Pro account is picked and 0.15% if the Max 20x account is picked

#### Scenario: Dollar plan without history
- **WHEN** Priya sends her first request on a model to a key with a $50.00 weekly budget
- **THEN** her request reserves $0.25

#### Scenario: No observed rate
- **WHEN** Priya has history on a model but the picked account has no header delta yet
- **THEN** her request reserves 0.5% of that account's window

### Requirement: Reservations expire
A reservation SHALL be released when its request fails, is cancelled or the client disconnects, and SHALL expire 10 minutes after its last heartbeat; an open request, streaming or not, renews its reservation every 2 minutes. A reaper SHALL remove expired reservations from the ledger.

#### Scenario: Failed request
- **WHEN** a request with a 0.5% reservation fails with a provider 500
- **THEN** its reservation is released and no longer counts in the gate

#### Scenario: Replica stops mid-request
- **WHEN** a gateway replica stops while holding a 0.5% reservation and never settles it
- **THEN** the reaper removes the reservation 10 minutes after its last heartbeat

#### Scenario: Long stream keeps its reservation
- **WHEN** a streamed answer sends only keepalives and no tokens for 9 minutes
- **THEN** its reservation is renewed every 2 minutes (at least 4 renewals) and still counts in the gate

#### Scenario: Stream reaches the total timeout
- **WHEN** that stream is still open 600 seconds after the request started (the gateway-runtime total timeout)
- **THEN** the gateway aborts it as a timeout and its reservation is released

#### Scenario: Long non-streaming request
- **WHEN** a non-streaming request stays open for 9 minutes 30 seconds before its answer
- **THEN** its reservation is renewed every 2 minutes and still counts in the gate when the answer arrives

### Requirement: Taper toward the limit
For percent plans each person's share of the limit headroom SHALL be multiplied by (limit minus window usage) divided by 20, capped between 0 and 1, a fixed rule with no owner control, so it falls linearly from limit minus 20 to zero at the limit. Gift lanes and the leftovers SHALL not be tapered.

#### Scenario: Halfway through the taper
- **WHEN** an account has limit 60%, is at 50%, has no gifts or reservations, and 2 people other than the owner are active
- **THEN** each of them may use at most 2.5% (10% headroom split by 2, times 0.5)

#### Scenario: Below the taper
- **WHEN** the same account is at 35%
- **THEN** the multiplier is 1 and each of them may use at most 12.5% (25% split by 2)

#### Scenario: At the limit
- **WHEN** the same account reaches 60% and leftovers are off
- **THEN** the multiplier is 0 and neither of them is served from the spare tokens

### Requirement: Pace estimate
For each window the owner's maximum pace SHALL be the 90th percentile of the owner's usage rate over the last 4 completed windows of that window, sampled in hourly buckets for windows up to 24 hours and daily buckets for longer windows, multiplied by 1 plus the group's leftover margin (default 0.5). With fewer than 2 completed windows the estimate SHALL be unavailable. The same estimator SHALL give a gift receiver's pace from their use of that gift.

#### Scenario: Pace from hourly buckets
- **WHEN** the owner's hourly usage rates over the last 4 completed 5-hour windows have a 90th percentile of 8% per hour and the margin is 0.5
- **THEN** the owner's maximum pace in the 5-hour window is 12% per hour

#### Scenario: Pace from daily buckets
- **WHEN** the owner's daily usage rates over the last 4 completed weekly windows have a 90th percentile of 10% per day and the margin is 0.5
- **THEN** the owner's maximum pace in the weekly window is 15% per day

#### Scenario: Cold start
- **WHEN** an account has 1 completed window
- **THEN** the owner's maximum pace is unavailable

### Requirement: Percentile method for the pace
The 90th percentile in the pace estimate SHALL use the nearest-rank method over complete buckets only; partial buckets are excluded.

#### Scenario: Twenty hourly buckets
- **WHEN** the last 4 completed 5-hour windows give 20 complete hourly rates of 1% to 20% per hour, one of each, and the margin is 0.5
- **THEN** the 90th percentile is the 18th value, 18% per hour, and the maximum pace is 27% per hour

#### Scenario: Partial bucket excluded
- **WHEN** one of the window's hourly buckets covers only 20 minutes and shows a rate of 60% per hour
- **THEN** that bucket is not used for the percentile

### Requirement: Give away what I won't use
When the owner turns on "Give away what I won't use" on a percent plan, the leftover level SHALL be 100% minus the owner's maximum pace times the time left in the window, and the leftovers SHALL be that level minus window usage, at least 0. Leftovers SHALL not be tapered. With no pace estimate the leftovers SHALL be 0. Near the reset this may use the owner's reserve, as the UI states.

#### Scenario: Near the reset
- **WHEN** an account with limit 60% and leftovers on is at 65% of its 5-hour window with 1 hour left, has no gifts or reservations, the owner's maximum pace is 15% per hour (90th percentile 10% per hour, margin 0.5), and Priya and Kenji are active
- **THEN** the leftover level is 85% and the leftovers are 20%, so each of them may use 10% while their tapered limit share is 0
- **AND** others may use the account until it reaches 85% although it is above 60%

#### Scenario: Early in the window
- **WHEN** the same account is at 30% with 4 hours left and only Priya is active
- **THEN** the leftover level is 40% and the leftovers are 10%, while her limit share is 30%
- **AND** Priya may use the larger share, so others may use the account only until 60%

#### Scenario: Weekly window in days
- **WHEN** an account with only a weekly window, limit 60% and leftovers on is at 60% with 2 days left and the owner's maximum pace is 15% per day
- **THEN** the leftover level is 70% and others may use the account until it reaches 70%

#### Scenario: No history yet
- **WHEN** an account with leftovers on and 1 completed window is at 65% with 1 hour left and limit 60%
- **THEN** leftovers are 0 and others are not served from the spare tokens

### Requirement: Every window must allow it
For an account with several windows (for example 5-hour and weekly), others SHALL be served only if every window allows it. The account's tokens left SHALL be shown as 100% minus the used percent of the most used window.

#### Scenario: Weekly window closes the gate
- **WHEN** an account's 5-hour window is at 46% and its weekly window is at 62%, with limit 60% and leftovers off
- **THEN** others are not served by it from the spare tokens
- **AND** it shows "38%" left

### Requirement: Fair split of the group's spare tokens
Each active person other than the owner SHALL get an equal split of each lane's headroom, recomputed on every routing decision: the lane's level (the limit, or the leftover level) minus window usage minus unused gift reservations. Their allowance SHALL be the larger of their tapered limit share and their leftover share. A person is active after a request through the group's spare tokens in the last 15 minutes; gift receivers using their gift SHALL not count.

#### Scenario: Four active people
- **WHEN** an account with limit 60% and leftovers off is at 30% with 10% of unused gifts reserved, and 4 people are active on its spare tokens
- **THEN** the limit headroom is 20%, the taper multiplier is 1 and each of them may use at most 5%

#### Scenario: Inactive person drops out
- **WHEN** one of the 4 people makes no request through the spare tokens for 15 minutes
- **THEN** the next routing decision splits the 20% among 3 people

### Requirement: The caller counts in the split
A caller who is not yet active SHALL count in the fair split of their own request, so the split is over the active people and the caller.

#### Scenario: First request in 15 minutes
- **WHEN** an account with limit 60% and leftovers off is at 30% with no gifts, 3 people are active on its spare tokens and Priya, not active, sends a request
- **THEN** her allowance is 7.5% (30% headroom split by 4)

### Requirement: A request fits the person's allowance
A request from someone other than the owner SHALL be served from the group's spare tokens only when the person's in-flight reservations on that account plus this request's reservation stay within their allowance. Turns of a pinned conversation follow the pinned conversation rule instead.

#### Scenario: Allowance reached
- **WHEN** Priya's allowance on an account is 5% and she has 5 requests in flight with 1% reservations each and sends another with a 1% reservation
- **THEN** the new request goes to the next source in her queue

#### Scenario: Room in the allowance
- **WHEN** Priya's allowance is 5% and she has 4 requests in flight with 1% reservations each and sends another with a 1% reservation
- **THEN** the account may serve it

### Requirement: Limit bounds
For percent and dollar plans owners SHALL only pick a limit between 10% and the group's highest limit (realm default 80%), in 5% steps, and not above the group's highest limit for the account's provider, which SHALL itself be between 10% and the group's highest limit in 5% steps. Bounds come from the group's sharing rules (see `litellm-admin`). The server MUST reject a limit outside the bounds.

#### Scenario: Limit above the bound
- **WHEN** an owner submits a limit of 85% and the highest limit is 80%
- **THEN** the server rejects it and the stored limit is unchanged

#### Scenario: Realm default applies
- **WHEN** a group has no highest-limit value
- **THEN** the realm default of 80% applies to its owners

#### Scenario: Provider bound
- **WHEN** the group's rules set a highest limit of 50% for Claude accounts
- **THEN** the limit slider for a Claude account ends at 50%

#### Scenario: Provider bound above the group bound
- **WHEN** an admin sets a highest limit of 85% for Claude accounts in a group whose highest limit is 80%
- **THEN** the server rejects it and the stored rules are unchanged

### Requirement: Lowered bounds clamp stored values
When an admin lowers a group's highest limit or biggest gift, the next sync SHALL first clamp stored limits and gifts to the new bounds; if an account's gifts then exceed its limit, its newest gifts SHALL shrink first in 5% steps; a gift that would go below 5% SHALL end and its receiver be told "gift ended". Owners and receivers SHALL be notified and each clamp audited. These system clamps are exempt from the minimum limit rule in `share-requests`.

#### Scenario: Highest limit lowered
- **WHEN** a group's highest limit is lowered from 80% to 50% and Ben's account has limit 70% and no gifts
- **THEN** after the next sync Ben's limit is 50% and Ben is notified

#### Scenario: Newest gift shrinks
- **WHEN** Ben's account has limit 70% with gifts of 30% to Tomás (approved first) and 25% to Priya (approved later), and the highest limit is lowered from 80% to 50%
- **THEN** after the next sync the limit is 50%, Priya's gift is 20% and Tomás's stays 30%
- **AND** Ben and Priya are notified and both clamps are in the audit log

#### Scenario: Newest gift ends
- **WHEN** the same account and gifts face a highest limit lowered to 30%
- **THEN** the limit is 30%, Priya's gift shrinks to 0 and ends, and Tomás's stays 30%

#### Scenario: Newest gift shrinks to 5%
- **WHEN** Ben's account has limit 60% with gifts of 30% to Tomás (approved first) and 10% to Priya (approved later), and the highest limit is lowered to 35%
- **THEN** after the next sync the limit is 35%, Priya's gift is 5% and Tomás's stays 30%

#### Scenario: Biggest gift lowered
- **WHEN** the biggest gift is lowered from 50% to 20% and Tomás has a 30% gift
- **THEN** after the next sync Tomás's gift is 20% and Tomás and the owner are notified

### Requirement: New account defaults
A new account SHALL start with sharing off. On percent and dollar plans its limit SHALL be the group's default limit (realm default 60%), lowered to the provider's highest limit when that is smaller; `rate_limited` and `unlimited` accounts have no limit.

#### Scenario: Default limit
- **WHEN** Ben connects a Gemini account in a group with no default-limit value
- **THEN** it has sharing off and limit 60%

#### Scenario: Provider bound below the default
- **WHEN** the group's highest limit for Claude accounts is 50% and Ben connects a Claude account
- **THEN** it starts with limit 50%

#### Scenario: Unlimited account
- **WHEN** Ben connects an account with plan type `unlimited`
- **THEN** it has sharing off and no limit

### Requirement: Gate decisions use the shared ledger
The gate SHALL read its state from the `redis-kc` ledger defined in `gateway-runtime`, so every gateway replica decides alike: window usage, reservations, gifts and their reservations, cooldowns, pins, 15-minute active sets, rolling 7-day settled spend per account, tokens per percent, pace history, membership and sharing rules. When `redis-kc` is unavailable the gate SHALL serve only the caller's own accounts from the replica's in-memory copy, refreshed every 30 seconds while it was up.

#### Scenario: Two replicas
- **WHEN** replica 1 reserves 0.5% on an account for Priya and replica 2 routes the next request a moment later
- **THEN** replica 2 counts Priya's 0.5% reservation

#### Scenario: Ledger down
- **WHEN** Redis is unavailable and Priya sends a request
- **THEN** only Priya's own accounts may serve it, gated by the replica's last known state

### Requirement: Slow ledger counts as unavailable
A `redis-kc` command that takes longer than 500 milliseconds SHALL count as `redis-kc` unavailable, and that request SHALL run in degraded mode from the replica's in-memory copy, serving only the caller's own accounts. There is no circuit breaker in v1.

#### Scenario: Ledger stalls
- **WHEN** `redis-kc` answers Priya's gate read after 700 milliseconds
- **THEN** her request is served only by her own accounts, gated by the replica's in-memory copy
- **AND** the next request whose ledger commands answer within 500 milliseconds is gated from `redis-kc` as usual

### Requirement: Routing reads only redis-kc
The routing strategy SHALL read membership, sharing rules and the ledger only from `redis-kc` and MUST NOT call keyconnect-api for a `/v1` request. keyconnect-api SHALL mirror membership into `redis-kc` on every change and rehydrate it from Postgres at start. The caller's group SHALL come only from this membership store; the LiteLLM team on the key MUST NOT be used for routing decisions.

#### Scenario: Key team not yet moved
- **WHEN** Ana moved from group "platform" to group "data", the membership store says "data" and her key's LiteLLM team is still "platform"
- **THEN** her next request is routed only to accounts of group "data"

#### Scenario: keyconnect-api down
- **WHEN** keyconnect-api is stopped and `redis-kc` is up
- **THEN** Priya's request is gated and routed from `redis-kc` as usual

### Requirement: Pinned conversations keep their account
A turn of a pinned conversation (see `gateway-runtime`) SHALL stay on its account while the account has any room for the caller: the taper, the caller's allowance, the limit and the leftover level MUST NOT move it. It SHALL move only at the hard limit (the window room after in-flight reservations is below the last-room rule for the caller), a cooldown, unknown usage, sharing turned off without a gift, or an inactive account. If the provider then rejects a signature, its error is returned.

#### Scenario: Pinned turn past the limit
- **WHEN** an account with limit 60% and leftovers off is at 63% with no reservations, and Priya's pinned conversation sends its next turn with a 0.5% reservation
- **THEN** the turn is served by the same account
- **AND** a new conversation from Priya goes to the next source in her queue

#### Scenario: Pinned turn at the hard limit
- **WHEN** the same account is at 99.4% with no reservations and Priya's pinned conversation sends a turn with a 0.5% reservation
- **THEN** the room of 0.6% is less than 1.0%, so the turn moves to the next source in her queue

#### Scenario: Signature rejected after a move
- **WHEN** the moved turn carries a thinking signature and the new account's provider rejects it with HTTP 400
- **THEN** the client receives that status and message unchanged

### Requirement: Unknown model price
For a routable model with no known price, dollar limits SHALL use the price of the highest-priced sibling model of the same provider family and SHALL mark the cost as an estimate. With no priced sibling they SHALL use the highest price across all families, marked as an estimate; the model stays routable.

#### Scenario: Brand-new model
- **WHEN** a request uses a new Anthropic model id not yet in any catalog on a pay-per-token key with a dollar limit
- **THEN** its cost is counted with the highest-priced Anthropic model's price and marked as an estimate

#### Scenario: No priced sibling
- **WHEN** a request uses a model of a provider family with no priced model on a pay-per-token key with a dollar limit
- **THEN** its cost is counted with the highest price in the catalog across all families, marked as an estimate, and the request is served

### Requirement: Last known usage in the account views
Every window in the account views (`GET /api/app/accounts`, the web account view and the group rows) SHALL carry
`last_used_pct`, the stored percentage also when the snapshot is stale, and `observed_at`, the snapshot time (ISO 8601).
`used_pct`, `known` and `left_pct` keep their meaning: a stale window still has `used_pct` null and does not count toward
`left_pct`. The clients show the last known values for a signed-out or stale row (desktop-client "Your accounts").

#### Scenario: Stale window keeps its last value
- **WHEN** an account's 5-hour snapshot of 20% was taken 2 hours 1 minute ago
- **THEN** that window reads `known` false, `used_pct` null, `last_used_pct` 20 and `observed_at` 2 hours 1 minute ago

### Requirement: The price of a person's own server is entered
Connecting a provider whose endpoint the person enters and whose models have no catalog price SHALL ask for "Input price, $ per 1M tokens" and "Output price, $ per 1M tokens", both required, 0 allowed, on every place that connects an account and in `seed.yaml`.

#### Scenario: Price missing
- **WHEN** someone connects an own server without the input price
- **THEN** the connect is refused with "Enter Input price, $ per 1M tokens."

### Requirement: The entered price counts everywhere
The entered price SHALL count for every model of that account: LiteLLM's cost, the cost in `request_events` (no estimate), reservations, weekly budgets and caps. It SHALL NOT price another account's models. An account connected without a price keeps "Unknown model price".

#### Scenario: Free own server
- **WHEN** a realm admin shares an own server with both prices 0 and a $1 budget, and members send 15 requests
- **THEN** all are served and the account's spend is $0

#### Scenario: Own server with a price
- **WHEN** the prices are $0.50 and $2 and a request uses 100,000 input and 10,000 output tokens
- **THEN** its cost is $0.07, not marked as an estimate, and the weekly spend grows by $0.07

#### Scenario: Earlier requests were counted at the highest price
- **WHEN** a member's last requests on a model cost $41.71 each as an estimate and the server is connected again with price 0
- **THEN** the member's next request is served

### Requirement: Limits hold on readings without headers
For an account whose usage comes only from the usage endpoint, group caps, gifts and spare limits SHALL bind as for accounts with header readings: a finished request SHALL count at once by estimate, each reading SHALL replace the estimates by dividing the measured increase among groups and people by their weighted tokens, a changed reset time without a drop in usage SHALL keep what was attributed, and a window SHALL be removed once a fully readable answer no longer lists it.

#### Scenario: Cap over several readings
- **WHEN** Z.ai sends no reset time, group "data" has a 10% cap and has used 10% over three readings
- **THEN** the group's next request is not served by the account

#### Scenario: Large request
- **WHEN** a plan was just connected at 0%, group "data" sent 90,000 and group "web" 10,000 weighted tokens, and the next reading shows 20%
- **THEN** 18% is attributed to "data" and 2% to "web"

#### Scenario: Tiny request next to outside use
- **WHEN** a small request and 5% of use outside KeyConnect were measured together, and nobody sent a request until the next reading
- **THEN** requests count 0.5% again and others are served

#### Scenario: Request finished during a reading
- **WHEN** a request finishes after the provider was asked and before its answer is stored
- **THEN** its estimate stays until the next reading

#### Scenario: Owner's limit between two readings
- **WHEN** Ben shares his Kimi plan up to 50%, the last reading says 49% and a request estimated at 2% has finished since
- **THEN** others are not served by it before the next reading

#### Scenario: Weekly limit gone
- **WHEN** a plan change makes Z.ai stop reporting the weekly limit
- **THEN** the weekly window is removed and the account keeps serving others

#### Scenario: Quiet night
- **WHEN** a Kimi plan shared with all groups served nobody for 10 hours and its token expired
- **THEN** the token is refreshed, the usage is read, and the first request in the morning is served

### Requirement: Usage read for Z.ai, Kimi and Gemini plans
Every subscription provider KeyConnect offers SHALL have a usage reading. Z.ai GLM Coding Plan, Kimi and Gemini plans SHALL be read from the provider's usage endpoint with the account's own credential, sent to the provider's fixed address only. Z.ai's tool-call limit SHALL be ignored. When a provider reports one window twice, the higher usage SHALL count. Gemini, which reports per model, SHALL count with its most used model as one daily window.

#### Scenario: Z.ai plan shared with all groups
- **WHEN** Z.ai reports 7% of the 5-hour and 53% of the weekly token limit for a plan shared with all groups
- **THEN** the account shows both windows and a member of any group with a cap is served by it

#### Scenario: Z.ai lite plan without a weekly limit
- **WHEN** Z.ai reports a 5-hour token limit and a tool-call limit only
- **THEN** the account has one 5-hour window and serves others

#### Scenario: Kimi reports the 5-hour window twice
- **WHEN** Kimi's `limits` say 100 of 100 used and `usages.limit_5h` says 0
- **THEN** the 5-hour window counts as 100% used

#### Scenario: Gemini model used up
- **WHEN** Gemini reports 0.2 remaining for one model and 0.9 for the others
- **THEN** the daily window counts as 80% used

### Requirement: Unreadable usage answers change nothing
An answer of a usage endpoint in an unknown form SHALL change no snapshot and SHALL be logged without its content.

#### Scenario: Unknown answer
- **WHEN** the usage endpoint answers a body without any known limit
- **THEN** the snapshots stay as they are and a warning names the account and provider, not the body
