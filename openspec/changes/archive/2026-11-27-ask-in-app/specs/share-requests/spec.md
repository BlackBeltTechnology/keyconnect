# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements
### Requirement: Group change ends sharing ties
When a user changes home group, is disabled, ends up in no group or in two or more groups without a home group, or their home group is deleted (see `identity`), the system SHALL end every gift the user gives or receives, close the user's open asks and asks to the user's accounts, and clear the user's queue and pins. When only an ask-only group link ends (the user leaves it, or it is deleted), only the gifts and asks between the user and that group's members SHALL end.

#### Scenario: Ana moves group
- **WHEN** Ana, who gives Tomás 10% and has a waiting ask to Ben, moves from group "platform" to group "data"
- **THEN** Tomás's gift from Ana ends and leaves his queue
- **AND** Ana's ask to Ben is closed
- **AND** Ana's queue holds only her own accounts and the new group's spare tokens

#### Scenario: Added to a second group
- **WHEN** Priya, who receives 20% from Ben and has a waiting ask to Kenji, is added to a second group and has no `keyconnect.homeGroup`
- **THEN** Priya's gift from Ben ends, her ask to Kenji is closed and her queue is cleared

#### Scenario: Back in one group
- **WHEN** Priya is then removed from the second group and is again only in her first group
- **THEN** her API keys work again
- **AND** her gift from Ben and her ask to Kenji do not come back, and she may ask again

#### Scenario: Ask-only link ends
- **WHEN** Ana leaves her ask-only group "design"
- **THEN** her gifts with "design" members end and those asks close; her "platform" gifts stay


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
