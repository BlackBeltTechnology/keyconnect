# quota Specification

## Purpose
Observe each account's real window usage and decide, before every request, which account in the caller's group may serve it, so the owner is never left short, others share what is allowed, and nothing paid for is lost at the reset.

## ADDED Requirements

### Requirement: Plan types
Every account SHALL have one plan type: `metered`, `prepaid`, `subscription_window`, `subscription_requests`, `rate_limited` or `unlimited`. Subscription accounts SHALL count percent of each provider window; pay-per-token accounts SHALL count dollars or tokens per period.

#### Scenario: Subscription counted in percent
- **WHEN** a Claude Max account reports 46% of its 5-hour window used
- **THEN** its usage for sharing decisions is 46% of that window

#### Scenario: Pay-per-token counted in dollars
- **WHEN** a pay-per-token OpenAI key has a sharing amount set as dollars per week
- **THEN** others' usage on it is counted in dollars against that weekly amount

### Requirement: Window snapshots from headers and usage endpoints
For each account window the system SHALL keep a snapshot of window, used percent, reset time and source. It SHALL update snapshots passively from the provider's rate-limit response headers on every successful call and actively from the provider's usage endpoint. Provider reset times SHALL be used without a cap and shown as "New tokens in {time}".

#### Scenario: Passive update from a response
- **WHEN** a Claude response carries rate-limit headers showing the 5-hour window at 52%
- **THEN** that account's 5-hour snapshot becomes 52% with source "headers" and the reset time from the headers

#### Scenario: Active update
- **WHEN** an account has no traffic and its usage endpoint reports the weekly window at 62%
- **THEN** that account's weekly snapshot becomes 62% with source "usage endpoint"

#### Scenario: Long reset not capped
- **WHEN** a Copilot monthly window reports a reset 9 days away
- **THEN** the account stays at its reported usage until then and shows "New tokens in 9 days"

### Requirement: Owner is never gated
Requests from an account's owner SHALL NOT be limited by sharing rules; the owner can use the account up to 100% of every window.

#### Scenario: Owner above the limit
- **WHEN** Ben's account limit is 60% and the window is at 75%
- **THEN** Ben's own request is served by that account

### Requirement: Limit gate for others
Others in the group SHALL be served by an account only while the total usage of the window is below the owner's limit ("Don't let others go over N%"), so the owner always keeps 100 minus the limit. The gate SHALL read total window usage, not per-person usage.

#### Scenario: Below the limit
- **WHEN** an account shared with limit 60% is at 46% and Priya (not the owner) sends a request
- **THEN** the account may serve it

#### Scenario: At the limit
- **WHEN** the same account reaches 60%
- **THEN** only the owner's requests are served by it

### Requirement: Optional taper
When a taper point is set below the limit, others' pace on the account SHALL shrink step by step from the taper point to zero at the limit.

#### Scenario: Taper from 40%
- **WHEN** an account has limit 60% and taper 40%, and the window is at 50%
- **THEN** others are allowed half of their normal pace on it
- **AND** at 60% they are allowed none

### Requirement: Give away what I won't use
When the owner turns on "Give away what I won't use", others SHALL also be served from the leftovers: what is left minus the owner's maximum pace times the time left times (1 + safety margin). Others may then use the larger of the limit headroom and the leftovers.

#### Scenario: Near the reset
- **WHEN** an account with limit 60% is at 65% used, 2% of the window time is left, and the owner's maximum pace forecast with margin is 10%
- **THEN** leftovers are 25% and others may use the account although it is above 60%

#### Scenario: Early in the window
- **WHEN** the same account is at 30% with 80% of the window time left and the forecast covers everything left
- **THEN** leftovers are 0 and others may use only the limit headroom

### Requirement: Every window must allow it
For an account with several windows (for example 5-hour and weekly), others SHALL be served only if every window allows it. The account's tokens left SHALL be shown as 100 minus the most used window.

#### Scenario: Weekly window closes the gate
- **WHEN** an account's 5-hour window is at 46% and its weekly window is at 62%, with limit 60%
- **THEN** others are not served by it
- **AND** it shows "38%" left

### Requirement: Fair split of the group's spare tokens
Each active person other than the owner SHALL get at most an equal split of an account's live headroom, so one person or script cannot drain it.

#### Scenario: Four active people
- **WHEN** an account has 20% headroom for others and 4 people are active on it
- **THEN** each of them may use at most 5% until the headroom changes

### Requirement: Admin bounds
Owners SHALL only pick a limit between 10% and the group's highest limit (default 80%), in 5% steps. New accounts SHALL start with limit 60% and sharing off. Bounds come from the group's Keycloak attributes with realm defaults (see `litellm-admin`), including lower highest limits per provider and the leftovers safety margin. The server MUST reject a limit above the bound.

#### Scenario: Limit above the bound
- **WHEN** an owner submits a limit of 85% and the highest limit is 80%
- **THEN** the server rejects it and the stored limit is unchanged

#### Scenario: Realm default applies
- **WHEN** a group has no highest-limit attribute
- **THEN** the realm default of 80% applies to its owners

#### Scenario: Provider bound
- **WHEN** the group's attributes set a highest limit of 50% for Claude accounts
- **THEN** the limit slider for a Claude account ends at 50%

### Requirement: Sticky routing per conversation
A conversation SHALL stay on the account that served its first turn, so the prompt cache is reused. A new conversation SHALL go to the first source in the caller's queue with room (see `share-requests`); within the group's spare tokens, to the account with the most room after the conversations already pinned there. It SHALL move only when that gate closes, on 429, or on failure.

#### Scenario: Follow-up turn
- **WHEN** turn 2 of a conversation arrives and its account still has room for the caller
- **THEN** it is served by the same account as turn 1

#### Scenario: New conversation on the group's spare tokens
- **WHEN** a new conversation reaches the group's spare tokens, account A has 40% room with two conversations pinned and account B has 35% room with none
- **THEN** it goes to whichever account has more room after the pinned conversations' expected use

#### Scenario: Gate closes mid-conversation
- **WHEN** the pinned account reaches the owner's limit
- **THEN** the next turn moves to the next source in the caller's queue and stays there

### Requirement: Cooldown until reset
When a provider answers 429 for an account, the system SHALL stop routing to that account until the provider's reported reset time and retry the request on the next source with room.

#### Scenario: 429 from a subscription
- **WHEN** a Claude account returns 429 with a reset 50 minutes away
- **THEN** the request is retried on the next source with room
- **AND** no request is routed to that account for 50 minutes

### Requirement: Routing stays inside the group
The system SHALL route a request only to accounts of the caller's group, never to accounts of another group.

#### Scenario: Other group has room
- **WHEN** every account in the caller's group is closed and an account in another group has room
- **THEN** the request is not routed to the other group's account

### Requirement: No room is an explicit error
When no source in the caller's queue has room, the system SHALL reject the request with HTTP 429 and a message saying no tokens are left, and SHALL NOT drop it or return an empty answer.

#### Scenario: Everything used up
- **WHEN** the caller's own accounts, gifts and the group's spare tokens are all closed
- **THEN** the request fails with HTTP 429 and a message that no tokens are left

### Requirement: Unknown model price
For a routable model with no known price, dollar limits SHALL use the price of a sibling model from the same provider and mark the cost as an estimate.

#### Scenario: Brand-new model
- **WHEN** a request uses a new Anthropic model id not yet in any catalog on a pay-per-token key with a weekly dollar amount
- **THEN** its cost is counted with a sibling Anthropic model's price and marked as an estimate
