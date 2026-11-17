# quota Specification

## Purpose
Observe each account's real usage and decide, before every request, whether an account in the caller's group may serve it: the owner is never refused by the gate and goes first, others share only what the owner allows, and leftovers the owner opts to give away are not lost at the reset.

## ADDED Requirements

### Requirement: Plan types
Every account SHALL have exactly one plan type: `subscription_window`, `subscription_requests`, `metered`, `prepaid`, `rate_limited` or `unlimited`. The plan type SHALL decide the unit of the limit and of gifts as defined in the following requirements.

#### Scenario: Plan type stored
- **WHEN** a Claude Max account is connected
- **THEN** its plan type is `subscription_window`

#### Scenario: Pay-per-token key
- **WHEN** a pay-per-token OpenAI key is connected
- **THEN** its plan type is `metered`

### Requirement: Window plans count percent per window
For `subscription_window` accounts the limit and gifts SHALL be percent of each provider window, and each window SHALL be gated separately.

#### Scenario: Subscription counted in percent
- **WHEN** a Claude Max account reports 46% of its 5-hour window used
- **THEN** its usage for sharing decisions in that window is 46%

### Requirement: Request plans count percent of the allowance
For `subscription_requests` accounts (GitHub Copilot) the limit and gifts SHALL be percent of the monthly request allowance, and each request SHALL count with the model's request multiplier.

#### Scenario: Multiplier applied
- **WHEN** a Copilot account has a 300-request monthly allowance and a request uses a model with multiplier 3
- **THEN** the request counts as 1% of the allowance

### Requirement: Dollar plans count dollars per rolling 7 days
For `metered` and `prepaid` accounts the limit and gifts SHALL be dollars per rolling 7 days at list price. Others SHALL be served only while their spend in the last 7 days plus in-flight reservations plus this request's reservation stays at or below the limit.

#### Scenario: Under the dollar limit
- **WHEN** others spent $19.00 on a key with a $20.00 limit in the last 7 days and Priya's reservation is $0.60
- **THEN** the key may serve Priya's request

#### Scenario: Over the dollar limit
- **WHEN** others spent $19.50 on the same key in the last 7 days and Priya's reservation is $0.60
- **THEN** the key does not serve Priya's request

### Requirement: Rate-limited and unlimited plans share by on and off only
For `rate_limited` and `unlimited` accounts sharing SHALL be on or off only, with no limit and no gifts. Others SHALL get an equal split of the account's parallel-request limit from its provider definition among active people other than the owner.

#### Scenario: Concurrency split
- **WHEN** a `rate_limited` account with sharing on allows 6 parallel requests and 3 people other than the owner are active on it
- **THEN** each of them has at most 2 requests in flight on it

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

### Requirement: Per-request window cost attribution
For each request the system SHALL estimate its cost in window percent as the request's tokens weighted by model price divided by the account's observed weighted tokens per percent from the last header deltas, and SHALL attribute it to the person and source (see `usage-kpis`).

#### Scenario: Estimate from observed rate
- **WHEN** a request uses 40,000 price-weighted tokens and the account's last header deltas show 20,000 price-weighted tokens per percent
- **THEN** the request is attributed 2% of the window

### Requirement: Attribution reconciled to provider totals
Each window the system SHALL reconcile the per-request estimates to the provider's header total and SHALL put the difference in an "outside KeyConnect" bucket shown in the window split.

#### Scenario: Use outside KeyConnect
- **WHEN** a window ends at 72% by the provider's headers and requests through KeyConnect were estimated at 65%
- **THEN** the window split shows 7% as "outside KeyConnect"

### Requirement: Owner is never refused by the gate
Requests from an account's owner MUST NOT be rejected by the sharing gate; the owner can use the account up to 100% of every window. When the account has room for only one more reservation, the owner's request SHALL take it before anyone else's.

#### Scenario: Owner above the limit
- **WHEN** Ben's account limit is 60% and the window is at 75%
- **THEN** Ben's own request is served by that account

#### Scenario: Owner goes first for the last room
- **WHEN** Ben's account is at 99.4% with no reservations, leftovers allow others up to 100%, and Ben and Priya each send a request with a 0.5% reservation at the same moment
- **THEN** Ben's request is served by the account
- **AND** Priya's request goes to the next source in her queue

### Requirement: Who the gate may serve
The gate SHALL serve only requests from the caller's own group (see `identity`). With sharing on it SHALL serve the owner, gift receivers within their gift and others within the limit. With sharing off it SHALL serve only the owner and receivers of active gifts.

#### Scenario: Sharing off
- **WHEN** "GLM Coding Plan" has sharing off and Tomás has an active 10% gift on it
- **THEN** Ben (owner) and Tomás are served by it
- **AND** Priya, without a gift, is not

#### Scenario: Other group has room
- **WHEN** every account in the caller's group is closed and an account in another group has room
- **THEN** the request is not served by the other group's account

### Requirement: Limit gate for others
Others SHALL be served by an account from the group's spare tokens only while window usage plus in-flight reservations plus unused gift reservations plus this request's reservation stays at or below the owner's limit ("Don't let others go over N%"). The gate SHALL read total window usage, not per-person usage.

#### Scenario: Below the limit
- **WHEN** an account shared with limit 60% is at 30%, with no gifts or reservations, and Priya (not the owner) sends a request with a 0.5% reservation
- **THEN** the account may serve it

#### Scenario: At the limit
- **WHEN** the same account reaches 60% and leftovers are off
- **THEN** only the owner's requests are served by it

### Requirement: In-flight reservations
Before routing, each request from someone other than the owner SHALL reserve its estimated cost in the shared ledger: the median cost of the caller's last 20 requests on that model, or 0.5% of the window (of the dollar limit for dollar plans) when there is no history. The reservation SHALL be settled with the attributed cost after the response. Overshoot above the allowed level MUST stay at or below 2 percentage points of the window.

#### Scenario: Default reservation
- **WHEN** Priya sends her first request on a model
- **THEN** 0.5% of the window is reserved for it until the response settles

#### Scenario: Twenty parallel requests
- **WHEN** Priya is the only active person, the account allows others up to 85% through leftovers, it is at 83% with no reservations, and Priya sends 20 parallel requests with 0.5% reservations each
- **THEN** 4 requests are served by the account and 16 go to the next source in her queue
- **AND** after all responses settle the window is at or below 87%

### Requirement: Taper toward the limit
For percent plans the group's spare tokens SHALL taper by a fixed rule with no owner control: each person's allowance from the spare tokens SHALL be multiplied by (limit minus window usage) divided by 20, capped between 0 and 1, so it falls linearly from limit minus 20 to zero at the limit. Gift lanes and leftovers SHALL not be tapered.

#### Scenario: Halfway through the taper
- **WHEN** an account has limit 60%, is at 50%, has no gifts or reservations, and 2 people other than the owner are active
- **THEN** each of them may use at most 2.5% (10% headroom split by 2, times 0.5)

#### Scenario: Below the taper
- **WHEN** the same account is at 35%
- **THEN** the multiplier is 1 and each of them may use at most 12.5%

#### Scenario: At the limit
- **WHEN** the same account reaches 60%
- **THEN** the multiplier is 0 and neither of them is served from the spare tokens

### Requirement: Pace estimate
The owner's maximum pace SHALL be the 90th percentile of the owner's hourly usage rate (percent of the window per hour) over the last 4 completed windows, multiplied by 1 plus the group's leftover margin (default 0.5). With fewer than 2 completed windows the estimate SHALL be unavailable. The same estimator SHALL give a gift receiver's pace from their use of that gift.

#### Scenario: Pace from history
- **WHEN** the owner's hourly usage rates over the last 4 completed 5-hour windows have a 90th percentile of 8% per hour and the margin is 0.5
- **THEN** the owner's maximum pace is 12% per hour

#### Scenario: Cold start
- **WHEN** an account has 1 completed window
- **THEN** the owner's maximum pace is unavailable

### Requirement: Give away what I won't use
When the owner turns on "Give away what I won't use" on a percent plan, leftovers SHALL be the window's remaining percent minus the owner's maximum pace times the hours left, and others MAY use the larger of the limit headroom and the leftovers. With no pace estimate the leftovers SHALL be 0. Near the reset this may use the owner's reserve, as the UI states.

#### Scenario: Near the reset
- **WHEN** an account with limit 60% and leftovers on is at 65% of its 5-hour window with 1 hour left, and the owner's maximum pace is 15% per hour (90th percentile 10% per hour, margin 0.5)
- **THEN** leftovers are 20% (35% left minus 15%)
- **AND** others may use the account until it reaches 85% although it is above 60%

#### Scenario: Early in the window
- **WHEN** the same account is at 30% with 4 hours left
- **THEN** leftovers are 10% (70% left minus 60%) and the limit headroom of 30% is larger
- **AND** others may use the account only until 60%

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
Each active person other than the owner SHALL get at most an equal split of an account's spare headroom, recomputed on every routing decision. A person is active when they made a request through the group's spare tokens in the last 15 minutes. Gift receivers using their gift SHALL not count in the split. A request SHALL fit when the person's in-flight reservations plus this one stay within their split.

#### Scenario: Four active people
- **WHEN** an account with limit 60% is at 30% with 10% of unused gifts reserved, and 4 people are active on its spare tokens
- **THEN** the spare headroom is 20% and each of them may use at most 5%

#### Scenario: Split reached
- **WHEN** in that split Priya has 10 requests in flight with 0.5% reservations each and sends another
- **THEN** the new request goes to the next source in her queue

#### Scenario: Inactive person drops out
- **WHEN** one of the 4 people makes no request through the spare tokens for 15 minutes
- **THEN** the next routing decision splits the 20% among 3 people

### Requirement: Limit bounds
Owners SHALL only pick a limit between 10% and the group's highest limit (realm default 80%), in 5% steps, and not above the group's highest limit for the account's provider. Bounds come from the group's sharing rules (see `litellm-admin`). The server MUST reject a limit outside the bounds.

#### Scenario: Limit above the bound
- **WHEN** an owner submits a limit of 85% and the highest limit is 80%
- **THEN** the server rejects it and the stored limit is unchanged

#### Scenario: Realm default applies
- **WHEN** a group has no highest-limit value
- **THEN** the realm default of 80% applies to its owners

#### Scenario: Provider bound
- **WHEN** the group's rules set a highest limit of 50% for Claude accounts
- **THEN** the limit slider for a Claude account ends at 50%

### Requirement: Lowered bounds clamp stored values
When an admin lowers a group's highest limit or biggest gift, stored limits and gifts above the new bound SHALL be clamped to it at the next sync and the affected owners SHALL be notified.

#### Scenario: Highest limit lowered
- **WHEN** a group's highest limit is lowered from 80% to 50% and Ben's account has limit 70%
- **THEN** after the next sync Ben's limit is 50% and Ben is notified

### Requirement: New account defaults
A new account SHALL start with sharing off and its limit set to the group's default limit (realm default 60%), lowered to the provider's highest limit when that is smaller.

#### Scenario: Default limit
- **WHEN** Ben connects a Gemini account in a group with no default-limit value
- **THEN** it has sharing off and limit 60%

#### Scenario: Provider bound below the default
- **WHEN** the group's highest limit for Claude accounts is 50% and Ben connects a Claude account
- **THEN** it starts with limit 50%

### Requirement: Gate decisions use the shared ledger
Window usage, reservations, gifts and cooldowns used by the gate SHALL be read from the shared Redis ledger defined in `gateway-runtime`, so every gateway replica makes the same decision. When the ledger is unavailable the gate SHALL serve only the caller's own accounts.

#### Scenario: Two replicas
- **WHEN** replica 1 reserves 0.5% on an account for Priya and replica 2 routes the next request a moment later
- **THEN** replica 2 counts Priya's 0.5% reservation

#### Scenario: Ledger down
- **WHEN** Redis is unavailable and Priya sends a request
- **THEN** only Priya's own accounts may serve it

### Requirement: Unknown model price
For a routable model with no known price, dollar limits SHALL use the price of the highest-priced sibling model of the same provider family and SHALL mark the cost as an estimate.

#### Scenario: Brand-new model
- **WHEN** a request uses a new Anthropic model id not yet in any catalog on a pay-per-token key with a dollar limit
- **THEN** its cost is counted with the highest-priced Anthropic model's price and marked as an estimate
