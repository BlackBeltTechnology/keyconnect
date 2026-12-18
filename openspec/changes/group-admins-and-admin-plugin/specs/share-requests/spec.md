# Spec Delta

## MODIFIED Requirements

### Requirement: Your queue
Each person SHALL have one ordered queue: their own accounts, then gifts in the order they were approved, then the group's spare tokens, last unless the person moved them while their group allows it ("Members may move the spare tokens"). A newly connected own account SHALL join right after the last own account in the current order; a new gift SHALL join just before the group's spare tokens when they are last, else at the end of the queue; an ended gift SHALL leave by itself. A gift on an account that is not active (see `subscription-accounts`) SHALL stay in the queue and be skipped.

#### Scenario: New gift joins the end
- **WHEN** Kenji says yes to Ben's ask and Ben's queue has 4 items before the group's spare tokens
- **THEN** Kenji's gift is number 5 and the group's spare tokens become number 6

#### Scenario: New own account
- **WHEN** Ben's queue is "GLM Coding Plan", "Claude Max 20x", "Copilot Business" (a gift), then the group's spare tokens, and Ben connects "Gemini Pro"
- **THEN** his queue becomes "GLM Coding Plan", "Claude Max 20x", "Gemini Pro", "Copilot Business", then the group's spare tokens

#### Scenario: New own account after a reorder
- **WHEN** Ben's queue is "Copilot Business" (a gift), "GLM Coding Plan", then the group's spare tokens, and Ben connects "Gemini Pro"
- **THEN** his queue becomes "Copilot Business", "GLM Coding Plan", "Gemini Pro", then the group's spare tokens

#### Scenario: Gift ends
- **WHEN** Tomás's gift to Ben ends
- **THEN** it leaves Ben's queue and the app shows "Tomás's gift on Copilot Business ended. It left your queue."

#### Scenario: Paused gift skipped
- **WHEN** Ben's queue is "GLM Coding Plan", "Copilot Business" (a gift), then the group's spare tokens, and Copilot Business is disabled by an admin
- **THEN** "Copilot Business" stays number 2 and Ben's requests that GLM Coding Plan cannot serve go to the group's spare tokens

#### Scenario: New gift after spare tokens moved first
- **WHEN** Ben's queue is "Group's spare tokens", "Claude Max 20x", "Copilot Business" (a gift) and Kenji says yes to his ask
- **THEN** his queue becomes "Group's spare tokens", "Claude Max 20x", "Copilot Business", then Kenji's gift

### Requirement: The queue picks the first item that serves the model
For a new conversation KeyConnect SHALL use the first queue item that can serve the requested model and has room for the caller (see `quota`). Within the group's spare tokens it SHALL rank the accounts that may serve the caller by the group's spare order (see "Spare order sort keys"; default: binding window reset earliest first, then most spare headroom), then the fewest pinned conversations, then account id, and pick the first. The errors when nothing serves or has room are defined in `gateway-runtime`.

#### Scenario: Use number 1 first
- **WHEN** a person's queue is "GLM Coding Plan", "Claude Max 20x", "Copilot Business", a request asks for a GLM model and the first item has room
- **THEN** the new conversation is served by "GLM Coding Plan"

#### Scenario: Skip items without the model
- **WHEN** the same person requests `anthropic/claude-sonnet-4-5`
- **THEN** "GLM Coding Plan" is skipped and the request is served by "Claude Max 20x"

#### Scenario: Earliest reset first in the spare tokens
- **WHEN** a new conversation reaches the group's spare tokens with the default order, Johnny's account has 50% spare headroom with its binding window resetting in 2 days and Derek's has 25% resetting in 6 hours
- **THEN** it goes to Derek's account

#### Scenario: Most headroom in the spare tokens
- **WHEN** with the default order account A has 38% spare headroom after in-flight reservations and account B 35%, and both binding windows reset at the same minute
- **THEN** it goes to account A

#### Scenario: Group order puts plan type first
- **WHEN** a group's spare order is `planType` rank (unlimited, subscription_window, metered), then `reset`, and an unlimited account and a Claude account resetting in 1 hour may both serve the caller
- **THEN** it goes to the unlimited account

#### Scenario: Nothing has room
- **WHEN** every queue item that serves the model is closed
- **THEN** the request fails with HTTP 429 `keyconnect_no_room` as defined in `gateway-runtime`

### Requirement: Reorder the queue
A person SHALL be able to move any item in their queue up or down, mixing own accounts, gifts and, when their group
allows it, the group's spare tokens. The first item cannot move up and the last cannot move down. The server SHALL
store an accepted order at once and SHALL answer HTTP 400 and change nothing unless a submitted order is an exact
permutation of the person's current queue; when the group does not allow moving the spare tokens, it SHALL also refuse
an order that does not end with them.

#### Scenario: Move a gift up
- **WHEN** Ben moves "Copilot Business" from number 3 to number 2
- **THEN** his next new conversation tries it before "Claude Max 20x"

#### Scenario: Spare tokens moved first
- **WHEN** Ben's group allows moving the spare tokens and he submits "Group's spare tokens, Claude Max 20x, Copilot Business"
- **THEN** the order is stored and his next new conversation tries the group's spare tokens first

#### Scenario: Spare tokens stay last
- **WHEN** the group does not allow moving the spare tokens and a client submits an order with them before a gift
- **THEN** the server answers HTTP 400 and the stored queue is unchanged

#### Scenario: Order with a missing or foreign item
- **WHEN** a client submits an order that leaves out one gift, or one that adds a gift id from another person's queue
- **THEN** the server answers HTTP 400 and the stored queue is unchanged

## ADDED Requirements

### Requirement: Spare order sort keys
The spare order SHALL compare accounts key by key. `reset` is the reset time of the account's binding window, the window with the least spare headroom; accounts without a window reset (dollar, `rate_limited`, `unlimited` plans) count as resetting never. `headroom` is spare headroom after in-flight reservations, as a percent of the unit. `planType`, `provider` and `owner` rank by a list; unlisted values go last. `capacity` is price-weighted tokens per percent, unknown last.

#### Scenario: Binding window decides the reset
- **WHEN** an account's 5-hour window has 30% spare headroom resetting in 2 hours and its weekly window 10% resetting in 4 days
- **THEN** its `reset` value is 4 days from now, because the weekly window binds

#### Scenario: Plan without a reset
- **WHEN** the default order compares a `metered` key with a Claude account resetting in 3 days
- **THEN** the Claude account ranks first

#### Scenario: People tried first
- **WHEN** the order is `owner` rank (ben, johnny) then `reset` earliest first, and Ben's account cannot serve the caller
- **THEN** Johnny's accounts rank first, then every other account by reset time

#### Scenario: Unlisted provider
- **WHEN** the order is `provider` rank (glm, anthropic) and a Gemini account may serve the caller
- **THEN** the Gemini account ranks after the GLM and Anthropic accounts

### Requirement: Spare order never widens access
The spare order SHALL only rank accounts the gate already allows for the caller. It MUST NOT change limits, gift lanes, the owner rule, the fair split, group isolation, the queue's own and gift items, or pinned conversations.

#### Scenario: Order cannot reach a closed account
- **WHEN** an account ranks first by the spare order but is at its limit for others
- **THEN** it is not picked and the next ranked account that has room serves the request

#### Scenario: Pinned conversation keeps its account
- **WHEN** a pinned conversation's next turn arrives after the group changed its spare order
- **THEN** it stays on its pinned account under the pinned conversation rule

### Requirement: Members may move the spare tokens
Each group's sharing rules SHALL carry `spareMovable` (default true). While it is true members may place the group's
spare tokens anywhere in their queue; while false they stay last. Turning it off SHALL move the spare tokens back to the
end of every member's stored queue, keeping the order of the other items, audited once for the group.

#### Scenario: Realm admin turns it off
- **WHEN** Ben has the spare tokens first and the realm admin turns off "Members can move the group's spare tokens" for his group
- **THEN** Ben's queue becomes "Claude Max 20x, Copilot Business, Group's spare tokens" and the next new conversation tries his own account first

