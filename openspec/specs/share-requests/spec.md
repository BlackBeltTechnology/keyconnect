# share-requests Specification

## Purpose
Let owners decide in plain words how much of each account others may use, let people ask each other for tokens and answer with rolling gifts, and give each person one ordered queue of where their tokens come from.

## Requirements

### Requirement: Owner sharing settings per account
For each own account the owner SHALL be able to set "Let my group use it" (on or off), "Don't let others go over N%" and "Give away what I won't use" (on or off), and save them. Saving SHALL take effect on the next request. Dollar plans show the limit as dollars per week of the weekly budget and have no "Give away what I won't use", and rate-limited and unlimited plans show only the on and off switch. Units, bounds and enforcement are defined in `quota`.

#### Scenario: Save a limit
- **WHEN** Ben turns on "Let my group use it", sets the slider to 60% and clicks Save on "Claude Max 20x"
- **THEN** the app shows "Saved. Others stop at 60% of Claude Max 20x."
- **AND** the next request from a group member is gated at 60%

#### Scenario: Turn sharing off
- **WHEN** Ben turns off "Let my group use it" on "GLM Coding Plan" and saves
- **THEN** the app shows "Saved. Only you use GLM Coding Plan."
- **AND** only Ben and people with an active gift from it are served by it

#### Scenario: Unlimited plan
- **WHEN** Ben expands an account with plan type `unlimited`
- **THEN** he sees "Let my group use it" and no limit slider and no gifts

#### Scenario: Dollar plan
- **WHEN** Ben sets the limit slider of an API key account with a $50 weekly budget to 40%
- **THEN** the limit shows $20 per week and no "Give away what I won't use" switch is offered

### Requirement: Live sentence under the limit
While the owner moves the limit slider, the app SHALL show "Others can use your tokens until N% are used. You are never stopped." With "Give away what I won't use" on it SHALL add "Near the reset, others may also use what you likely won't." The sentence MUST NOT promise that the rest stays reserved for the owner.

#### Scenario: Slider at 70%
- **WHEN** the owner moves the slider to 70% with leftovers off
- **THEN** the sentence reads "Others can use your tokens until 70% are used. You are never stopped."

#### Scenario: Leftovers on
- **WHEN** the owner moves the slider to 70% with "Give away what I won't use" on
- **THEN** the sentence reads "Others can use your tokens until 70% are used. You are never stopped. Near the reset, others may also use what you likely won't."

### Requirement: Limit cannot drop below active gifts
The lowest limit the owner can pick SHALL be the larger of 10% and the sum of the account's active gifts (on dollar plans as a percent of the weekly budget) rounded up to a multiple of 5. The server MUST reject a lower limit from the owner. System clamps after a lowered group bound are exempt (see `quota`).

#### Scenario: Gifts set the minimum
- **WHEN** an account gives 15% to Tomás and 20% to Priya
- **THEN** the limit slider starts at 35%
- **AND** a submitted limit of 30% is rejected

#### Scenario: Small gifts
- **WHEN** an account gives 5% to Tomás only
- **THEN** the limit slider starts at 10%

#### Scenario: Dollar gifts set the minimum
- **WHEN** an API key account with a $50 weekly budget gives $8 per week to Tomás and $5 per week to Priya
- **THEN** the gifts are 26% of the budget and the limit slider starts at 30%

#### Scenario: System clamp is exempt
- **WHEN** a lowered highest limit clamps an account with 35% of gifts to a limit of 30%
- **THEN** the clamp is applied as defined in `quota` and is not rejected by this rule

### Requirement: Ask someone for tokens
A user SHALL be able to ask any member of their own group, or of a group linked by an ask-only membership in either direction (identity), for a share of one of that member's accounts: 5% to the owner's group's biggest gift (default 50%) in 5% steps, default the smaller of 20% and the biggest gift; on dollar plans the same steps of the weekly budget in dollars per week; for "1 day", "1 week" (default) or "Until stopped"; with an optional plain-text message of up to 200 characters, control characters stripped, line breaks made spaces (longer: HTTP 400). The owner SHALL be notified.

#### Scenario: Send an ask
- **WHEN** Ben asks Kenji for 25% of "Gemini Pro" for 1 week
- **THEN** the app shows "Sent. Kenji gets a notification."
- **AND** Kenji's account row in Ben's app shows "Asked for 25%" instead of "Ask"
- **AND** the ask appears under "You asked" with the status "Waiting"

#### Scenario: Ask above the biggest gift
- **WHEN** a client submits an ask for 60% and the biggest gift is 50%
- **THEN** the server rejects it

#### Scenario: Small biggest gift
- **WHEN** a group's biggest gift is 10% and Ben opens the ask sheet
- **THEN** the amount ranges from 5% to 10% and starts at 10%

#### Scenario: Dollar plan ask
- **WHEN** Ben asks for tokens on an API key account with a $100 weekly budget and a biggest gift of 50%
- **THEN** the amount is offered from $5 to $50 per week in $5 steps, starting at $20
- **AND** a submitted ask for $55 per week is rejected

#### Scenario: Ask message
- **WHEN** Ben sends an ask with the message "need it\nfor a demo" and another with a 201-character message
- **THEN** the first is stored as "need it for a demo" and the second is refused with HTTP 400

#### Scenario: Account needs sign-in
- **WHEN** the account's owner needs to sign in again
- **THEN** that account cannot be asked and shows "Signed out"

### Requirement: Which asks are accepted
The server SHALL accept an ask only for an active account whose plan type allows gifts, owned by someone other than the asker. It MUST reject an ask to an account that needs login; to an account paused or removed by an admin ("Paused by an admin"); to an account with under 5% room left to give ("Not enough room to ask"); a second open ask by the same asker for the same account; a sixth open ask by the same asker; and a repeat of an ask answered "No thanks" less than 24 hours earlier.

#### Scenario: Self-ask
- **WHEN** Ben submits an ask for his own "Claude Max 20x"
- **THEN** the server rejects it

#### Scenario: Unlimited account
- **WHEN** Priya submits an ask for an account with plan type `unlimited`
- **THEN** the server rejects it

#### Scenario: Account not active
- **WHEN** Priya submits an ask for Kenji's account while it needs login
- **THEN** the server rejects it and Kenji is not notified

#### Scenario: Paused by an admin
- **WHEN** Priya submits an ask for Kenji's account after an admin paused it
- **THEN** the server rejects it with "Paused by an admin" and Kenji is not notified

#### Scenario: Not enough room to ask
- **WHEN** Priya submits an ask for Ben's "Claude Max 20x", which has 4% room left to give
- **THEN** the server rejects it with "Not enough room to ask"

#### Scenario: Duplicate open ask
- **WHEN** Priya has a waiting ask for "Claude Max 20x" and submits another for it
- **THEN** the server rejects the second ask

#### Scenario: Too many open asks
- **WHEN** Priya has 5 waiting asks and submits a sixth
- **THEN** the server rejects it

#### Scenario: Asking again after no
- **WHEN** Ben answered "No thanks" to Priya's ask 23 hours ago and Priya asks again for the same account
- **THEN** the server rejects it
- **AND** the same ask 25 hours after the answer is accepted

### Requirement: Asks to an account whose refresh is failing
The server MUST reject an ask to an account in the state "refresh failing" (see `subscription-accounts`) with "Not available right now" and SHALL not notify its owner.

#### Scenario: Refresh failing
- **WHEN** Priya submits an ask for Kenji's account while it shows "refresh failing"
- **THEN** the server rejects it with "Not available right now" and Kenji is not notified

### Requirement: Asks stay inside the group
The server MUST only accept asks to, and gifts for, members of the caller's own group, checked from the caller's identity on every request. There SHALL be no group-to-group asks or gifts.

#### Scenario: Ask to another group
- **WHEN** a client submits an ask for an account owned by a user in another group
- **THEN** the server rejects it and no notification is sent

### Requirement: Ask expiry
An unanswered ask SHALL expire after the group's ask expiry (default 7 days) and SHALL then no longer be answerable.

#### Scenario: Old ask
- **WHEN** an ask has been waiting for 7 days with the default expiry
- **THEN** it disappears from the owner's "People asking you"
- **AND** answering it is rejected
- **AND** the asker sees it marked "No answer" and may ask again

#### Scenario: No thanks has no reason
- **WHEN** the owner answers "No thanks"
- **THEN** the asker is told "No thanks" with no reason field

### Requirement: Asks close with their account
Open asks for an account SHALL close automatically when the account is disconnected and MUST NOT be answerable afterwards.

#### Scenario: Account disconnected
- **WHEN** Kenji disconnects "Gemini Pro" while Ben's ask for it is waiting
- **THEN** Ben's ask is closed and answering it is rejected

### Requirement: Answer an ask
The owner SHALL answer an ask with "Yes, give N%" or "No thanks". The amount SHALL default to the asked amount, capped by the room left to give: the smaller of the biggest gift and the owner's limit minus gifts already given (on dollar plans both as dollars of the weekly budget), rounded down to the step (5%, or $5). Below 5% or $5 no gift is possible and "Yes" is disabled. The owner MAY lower it before saying yes.

#### Scenario: Ask card
- **WHEN** Priya asks Ben for 20% of "Claude Max 20x" for 1 week, the account has limit 60% with 15% already given, and leftovers are off
- **THEN** Ben sees "Priya asks: can I get 20% of your Claude Max 20x every week?" and "For 1 week"
- **AND** the slider ranges from 5% to 45% and starts at 20%, with no explanatory hint under it

#### Scenario: Say yes
- **WHEN** Ben clicks "Yes, give 20%"
- **THEN** the app shows "Priya now gets 20% of Claude Max 20x every week"
- **AND** the ask leaves "People asking you"

#### Scenario: Say no
- **WHEN** Ben clicks "No thanks"
- **THEN** the app shows "Told Priya no, nicely"
- **AND** Priya's ask shows "Said no"

#### Scenario: Biggest gift caps the slider
- **WHEN** Priya asks Ben for 50% of an account with limit 80% and 10% already given, in a group whose biggest gift is 50%
- **THEN** the slider ranges from 5% to 50% (the smaller of 50% and 70%) and starts at 50%

#### Scenario: Room not a step multiple
- **WHEN** an API key account has room left to give of $47.50 per week
- **THEN** the slider ends at $45 per week

#### Scenario: Gift above what is left
- **WHEN** a client submits a gift larger than the owner's limit minus gifts already given
- **THEN** the server rejects it

### Requirement: Not enough room to give
When the room left to give is under 5%, the app SHALL disable the "Yes" button and show "Not enough room left to give".

#### Scenario: Limit fully given
- **WHEN** an account has limit 50% and gives 25% to Tomás and 25% to Priya, and Kenji asks for 10%
- **THEN** the "Yes" button is disabled and the card shows "Not enough room left to give"

### Requirement: Approvals are checked transactionally
The server SHALL check and record each approval in one transaction against the account's current gifts, so concurrent approvals MUST NOT exceed the room left to give.

#### Scenario: Two approvals at once
- **WHEN** an account has 45% room left to give and approvals of 25% for Priya and 25% for Kenji arrive at the same moment
- **THEN** exactly one approval succeeds
- **AND** the other is rejected and the owner sees 20% room left

### Requirement: Rolling gifts
A gift SHALL be the given percent of every window of the account (both 5-hour and weekly for Claude), renewing at each reset, labelled by the account's longest window ("every 5 hours", "every day", "every week", "every month"). For dollar plans a gift SHALL be dollars per rolling 7 days, labelled "every week", reserving the gift minus the receiver's spend through it in the rolling 7 days. Rate-limited and unlimited accounts SHALL have no gifts.

#### Scenario: Renewal
- **WHEN** Tomás used his full 10% weekly gift and the weekly window resets
- **THEN** he has 10% again from that account

#### Scenario: Every window counts
- **WHEN** Tomás has a 10% gift on a Claude account and used 10% of the current 5-hour window but 6% of the week through it
- **THEN** he is not served from the gift until the 5-hour window resets

#### Scenario: Label names the longest window
- **WHEN** Ben gives Priya 20% of "Claude Max 20x", which has 5-hour and weekly windows
- **THEN** the gift is labelled "20% every week"

#### Scenario: Dollar gift on rolling spend
- **WHEN** Tomás has a $10 every week gift on an API key account and spent $4 through it, all on Monday at 09:00
- **THEN** $6 of the gift stays reserved for him until the following Monday at 09:00
- **AND** from then on the full $10 is reserved for him again

### Requirement: Gift duration
A gift SHALL last for the asked duration ("1 day", "1 week") or until the owner stops it, and SHALL end at the end of its duration even in the middle of a window.

#### Scenario: Duration ends mid-window
- **WHEN** a 1-day gift on a weekly window starts Monday at 09:00
- **THEN** it ends Tuesday at 09:00 and the receiver is no longer served from it, although the weekly window has not reset

#### Scenario: Duration runs out
- **WHEN** a 1-week gift reaches 7 days
- **THEN** it ends and the receiver is no longer served from it

### Requirement: Gift is a reserved lane inside the limit
A gift SHALL live inside the owner's limit and be reserved against the group's spare tokens until the receiver has used it in that window, so others cannot use it up, and SHALL yield to the owner. The receiver's usage SHALL count against the gift first, then the spare tokens. Each reservation SHALL come from one lane: the gift when the whole reservation fits, otherwise the spare allowance, or none. An unused gift SHALL keep serving while the account has any room (last-room rule in `quota`).

#### Scenario: Reserved against the group
- **WHEN** an account has limit 60%, Tomás has a 15% gift he has not used, and the window is at 45%
- **THEN** group members without a gift are not served by it
- **AND** Tomás is

#### Scenario: Reservation larger than the gift left
- **WHEN** Tomás has 0.2% of his gift left, no spare allowance, and sends a request with a 0.5% reservation
- **THEN** the request is not served by that account and goes to the next source in his queue

#### Scenario: Gift past the limit
- **WHEN** an account has limit 60%, the owner's use has brought it to 75%, and Tomás has 10% of his gift unused
- **THEN** Tomás's request with a 0.5% reservation is served from his gift

#### Scenario: Gift used up
- **WHEN** Tomás has used his full gift and the account still has spare headroom
- **THEN** his next request on it counts against the group's spare tokens and he counts in the fair split (see `quota`)

### Requirement: Unused gift released near the reset
On percent plans, in the final 10% of a window's time, the unused part of a gift that the receiver will not need at their pace (estimator defined in `quota`) SHALL be released to the group's spare tokens. With no pace estimate for the receiver nothing SHALL be released early.

#### Scenario: Release in the final hours
- **WHEN** a weekly window has 10 hours left (within its final 16.8 hours), Tomás used 5% of his 15% gift, and his pace on the gift from daily buckets is 14.4% per day (90th percentile 9.6% per day, margin 0.5)
- **THEN** he needs 6% in the 10 hours left (14.4% times 10/24), so 6% stays reserved for Tomás and 4% of his unused 10% is released to the group's spare tokens

#### Scenario: Too early to release
- **WHEN** the same window has 20 hours left
- **THEN** Tomás's unused 10% stays fully reserved

#### Scenario: New receiver
- **WHEN** Tomás's gift has fewer than 2 completed windows of use and the window has 10 hours left
- **THEN** his unused gift stays fully reserved

### Requirement: Stop a gift
The owner SHALL be able to stop any gift they give at any time; it SHALL end immediately and leave the receiver's queue.

#### Scenario: Owner stops a gift
- **WHEN** Ben clicks "Stop" next to "Tomás Silva · 15% every week"
- **THEN** the app shows "Tomás no longer gets tokens from Claude Max 20x"
- **AND** Tomás's next request is not served from that gift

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

### Requirement: Group change ends sharing ties
When a user changes home group, is suspended, loses their home group, or their home group is deleted (see `identity`), the system SHALL end every gift the user gives or receives, close the user's open asks and asks to the user's accounts, and clear the user's queue and pins. When only an ask-only membership ends (the user leaves it, or the group is deleted), only the gifts and asks between the user and that group's members SHALL end.

#### Scenario: Ana moves group
- **WHEN** Ana, who gives Tomás 10% and has a waiting ask to Ben, moves from group "platform" to group "data"
- **THEN** Tomás's gift from Ana ends and leaves his queue
- **AND** Ana's ask to Ben is closed
- **AND** Ana's queue holds only her own accounts and the new group's spare tokens

#### Scenario: Added to a second group
- **WHEN** Priya, who receives 20% from Ben and has a waiting ask to Kenji, is added to a second group as her new home group, so she loses "platform" as home
- **THEN** Priya's gift from Ben ends, her ask to Kenji is closed and her queue is cleared

#### Scenario: Back in one group
- **WHEN** Priya then gets her home group back
- **THEN** her API keys work again
- **AND** her gift from Ben and her ask to Kenji do not come back, and she may ask again

#### Scenario: Ask-only link ends
- **WHEN** Ana leaves her ask-only group "design"
- **THEN** her gifts with "design" members end and those asks close; her "platform" gifts stay

### Requirement: Sharing actions are desktop-only
Asking, answering, giving, stopping a gift and reordering the queue SHALL be available only in the desktop app; the web client only shows the count of open asks (see `web-frontend`).

#### Scenario: Answer from the web client
- **WHEN** Ben has 2 open asks and opens the web client
- **THEN** he sees the count 2 with "Answer in the desktop app" and no answer buttons

### Requirement: Ask and answer notifications
The desktop app SHALL notify the owner of a new ask with "Yes, give {pct}%", "Open" and "Later", where {pct} is the asked amount capped by the room left to give. It SHALL notify the asker of a yes with "{name} said yes. You get {pct}% of {account} every {window}. It's number {position} in your queue." and of a no. Delivery and catch-up are defined in `desktop-client`.

#### Scenario: Answer from the notification
- **WHEN** Priya asks Ben for 20% and Ben clicks "Yes, give 20%" in the notification
- **THEN** the gift is created without opening the app

#### Scenario: Said yes
- **WHEN** Kenji gives Ben 25% of "Gemini Pro" and it joins Ben's queue as number 5
- **THEN** Ben is notified "Kenji said yes" with "You get 25% of Gemini Pro every day. It's number 5 in your queue."

### Requirement: Account names in asks and gifts
Asks, gifts, the askable list, the queue and their notifications SHALL name an account by its name (subscription-accounts "Account names") with the provider name beside it (`account_label` / `label` and `provider_name` in the bodies), never by the provider email. Texts for other people SHALL write a chosen name with its provider ("Ben's 'Work' (Claude)") and a default name as is ("Ben's Claude 2"); the app shows the provider under the name.

#### Scenario: Chosen name in a yes
- **WHEN** Ben gives Priya 20% of his account named "Work" (Claude)
- **THEN** Priya is told "You get 20% of 'Work' (Claude) every week."
- **AND** her ask list shows "Work" with "Claude" under it

### Requirement: Notification answers check the room
When the server finds less than 5% room left to give for an ask, its notification SHALL show "Not enough room left to give" instead of the Yes action. A Yes from a notification SHALL be checked against the room on the server like any approval.

#### Scenario: Room gone before the notification
- **WHEN** Kenji asks Ben for 10% of an account with limit 50% and 50% already given
- **THEN** Ben's notification shows "Not enough room left to give", "Open" and "Later" and no Yes action

#### Scenario: Room taken after the notification
- **WHEN** Ben's notification offers "Yes, give 20%" but another approval leaves 10% room before he clicks it
- **THEN** the server rejects the Yes and no gift is created

### Requirement: Gift almost gone notification
When a gift the user receives reaches 80% used in the account window closest to exhaustion, the desktop app SHALL notify the user once for that window, if "Tokens someone gives you are almost gone" is turned on (off by default).

#### Scenario: Off by default
- **WHEN** a new user's gift is nearly used
- **THEN** no notification is shown until they turn the setting on

#### Scenario: Threshold reached once
- **WHEN** the setting is on and a 10% gift on a Claude account has 8% used in the current 5-hour window and 5% in the week
- **THEN** one notification is shown for the 5-hour window, and none again until that window resets

### Requirement: Gifts are audited
Every ask answer, gift creation, gift change and gift stop SHALL be written to the KeyConnect `audit_events` table with who, what, before, after and source.

#### Scenario: Gift stopped
- **WHEN** Ben stops Tomás's gift
- **THEN** the audit log records Ben, the account, the gift of 15% before and no gift after

### Requirement: The queue lists the spare tokens' accounts
The queue response SHALL list, with the spare tokens item, the accounts of other members of the caller's group that the group may use: id, name, provider, owner, and the percent left for the group now (the smallest over its windows of the group's level minus usage minus unused gift reservations, at least 0), or "needs sign-in". The caller's own accounts are not listed. Routing is unchanged.

#### Scenario: Bob reads his queue
- **WHEN** Bob has no accounts and no gifts, and Ben lets the group use "Claude1" up to 70% with 16% used this week and 34% of 5-hour
- **THEN** Bob's queue is one spare tokens item listing "Claude1", owner Ben, 36% left for the group

#### Scenario: Owner signed out
- **WHEN** Priya's shared "GLM Coding Plan" needs a new sign-in
- **THEN** it is listed with "needs sign-in" and no percent

#### Scenario: Own account not listed
- **WHEN** Ben reads his own queue
- **THEN** "Claude1" is listed as his own account and not inside the spare tokens

### Requirement: The queue reports running low
The queue response SHALL carry `low` when the item before the spare tokens with the most left has 15% or less left in its current window (percent, window label, reset time), or `out` when none has anything left. For users with "Running low" on, the server SHALL emit one app event per window and reset for each (`queue.low`, `queue.out`).

#### Scenario: Low once per window
- **WHEN** Bob's only gift drops to 12% and then to 8% left in the same week
- **THEN** his queue reports low with 8% and exactly one `queue.low` event was emitted that week

#### Scenario: Out
- **WHEN** every item before Bob's spare tokens has 0% left
- **THEN** his queue reports out and one `queue.out` event is emitted

#### Scenario: Turned off
- **WHEN** Bob turned "Running low" off
- **THEN** his queue still reports low but no event is emitted

### Requirement: Askable accounts carry their room
The askable accounts response SHALL include for each account the percent that can still be asked for now (the room left to give under the owner's limit, at least 0), so the app can sort by it.

#### Scenario: Room in the list
- **WHEN** Ben's "Claude Max" has a 60% limit and gifts of 6% given
- **THEN** it is listed with 54%

### Requirement: Asks and gifts across ask-only groups
Asks and gifts between a user and a member of a group linked by an ask-only membership SHALL follow the owner's group rules (biggest gift, limits, room) and the owner's account, exactly as inside one group, and SHALL never make either side's spare tokens available to the other.

#### Scenario: Ask across groups
- **WHEN** Ana (home "platform", ask-only "design") asks Kenji of "design" for 20% of "GPT Team"
- **THEN** the ask is accepted with "design"'s biggest gift as the maximum and Kenji is notified

#### Scenario: Asked from the other side
- **WHEN** Kenji of "design" opens his ask picker
- **THEN** he can ask Ana for her askable "platform" accounts

#### Scenario: Not linked
- **WHEN** a member of "data" (no ask-only link to "platform") asks for Ana's account
- **THEN** the server rejects it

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
