# share-requests Specification

## Purpose
Let owners decide in plain words how much of each account others may use, let people ask each other for tokens and answer with rolling gifts, and give each person one ordered queue of where their tokens come from.

## ADDED Requirements

### Requirement: Owner sharing settings per account
For each own account the owner SHALL be able to set "Let my group use it" (on or off), "Don't let others go over N%" (10% to the group's highest limit, 5% steps) and "Give away what I won't use" (on or off), and save them. Saving SHALL take effect on the next request. Bounds and enforcement are defined in `quota`.

#### Scenario: Save a limit
- **WHEN** Ben turns on "Let my group use it", sets the slider to 60% and clicks Save on "Claude Max 20x"
- **THEN** the app shows "Saved. Others stop at 60% of Claude Max 20x."
- **AND** the next request from a group member is gated at 60%

#### Scenario: Turn sharing off
- **WHEN** Ben turns off "Let my group use it" on "GLM Coding Plan" and saves
- **THEN** the app shows "Saved. Only you use GLM Coding Plan."
- **AND** only Ben and people he gives tokens to are served by it

### Requirement: Live sentence under the limit
While the owner moves the limit slider, the app SHALL show "Others can use your tokens until N% are used. The other M% are always yours." with M equal to 100 minus N.

#### Scenario: Slider at 70%
- **WHEN** the owner moves the slider to 70%
- **THEN** the sentence reads "Others can use your tokens until 70% are used. The other 30% are always yours."

### Requirement: Ask someone for tokens
A user SHALL be able to ask any member of their own group for a percentage of one of that member's accounts: 5% to the group's biggest gift (default 50%) in 5% steps, default 20%; for "1 day", "1 week" (default) or "Until stopped"; with an optional message. The owner SHALL be notified.

#### Scenario: Send an ask
- **WHEN** Ben asks Kenji for 25% of "Gemini Pro" for 1 week
- **THEN** the app shows "Sent. Kenji gets a notification."
- **AND** Kenji's account row in Ben's app shows "Asked for 25%" instead of "Ask Kenji"
- **AND** the ask appears under "You asked" with the status "Waiting"

#### Scenario: Ask above the biggest gift
- **WHEN** a client submits an ask for 60% and the biggest gift is 50%
- **THEN** the server rejects it

#### Scenario: Account needs sign-in
- **WHEN** the account's owner needs to sign in again
- **THEN** the "Ask {name}" button is disabled for that account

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
- **THEN** the asker is told "No thanks" with no reason field, and may ask again

### Requirement: Answer an ask
The owner SHALL answer an ask with "Yes, give N%" or "No thanks". The amount SHALL default to the asked percentage, capped by what the owner can still give: the smaller of the biggest gift and the owner's limit minus gifts already given. The owner MAY lower it before saying yes.

#### Scenario: Ask card
- **WHEN** Priya asks Ben for 20% of "Claude Max 20x" for 1 week, and the account has limit 60% with 15% already given
- **THEN** Ben sees "Priya asks: can I get 20% of your Claude Max 20x every week?" and "For 1 week"
- **AND** the slider ranges from 5% to 45% and starts at 20%
- **AND** the hint reads "Fresh every week. It comes out of the 60% others may use, so your 40% stay yours."

#### Scenario: Say yes
- **WHEN** Ben clicks "Yes, give 20%"
- **THEN** the app shows "Priya now gets 20% of Claude Max 20x every week"
- **AND** the ask leaves "People asking you"

#### Scenario: Say no
- **WHEN** Ben clicks "No thanks"
- **THEN** the app shows "Told Priya no, nicely"
- **AND** Priya's ask shows "Said no"

#### Scenario: Gift above what is left
- **WHEN** a client submits a gift larger than the owner's limit minus gifts already given
- **THEN** the server rejects it

### Requirement: Rolling gifts
A gift SHALL be a percentage of every window of the account that renews at each reset, labelled by the window ("every 5 hours", "every week", "every day", "every month"). It SHALL last for the asked duration ("1 day", "1 week") or until the owner stops it, and SHALL end by itself when its duration runs out.

#### Scenario: Renewal
- **WHEN** Tomás used his full 10% weekly gift and the weekly window resets
- **THEN** he has 10% again from that account

#### Scenario: Duration runs out
- **WHEN** a 1-week gift reaches 7 days
- **THEN** it ends and the receiver is no longer served from it

### Requirement: Gift is a reserved lane inside the limit
A gift SHALL live inside the owner's limit and be reserved against the group's spare tokens, so others cannot use it up. It SHALL still yield to the owner. Whatever the receiver has not used near the reset SHALL be released to everyone. Usage by the receiver SHALL count against the gift first, then the group's spare tokens.

#### Scenario: Reserved against the group
- **WHEN** an account has limit 60%, Tomás has a 15% gift he has not used, and the window is at 45%
- **THEN** group members without a gift are not served by it
- **AND** Tomás is

#### Scenario: Gift used up
- **WHEN** Tomás has used his full gift and the account still has group headroom
- **THEN** his next request on it counts against the group's spare tokens

#### Scenario: Unused gift released
- **WHEN** the reset is near and Tomás cannot use the rest of his gift before it
- **THEN** the rest is available to others in the group

### Requirement: Stop a gift
The owner SHALL be able to stop any gift they give at any time; it SHALL end immediately and leave the receiver's queue.

#### Scenario: Owner stops a gift
- **WHEN** Ben clicks "Stop" next to "Tomás Silva · 15% every week"
- **THEN** the app shows "Tomás no longer gets tokens from Claude Max 20x"
- **AND** Tomás's next request is not served from that gift

### Requirement: Your queue
Each person SHALL have one ordered queue: their own accounts, then gifts in the order they were approved, then the group's spare tokens, always last. KeyConnect SHALL use the first item with room. A new gift SHALL join the end before the group's spare tokens; an ended gift SHALL leave by itself.

#### Scenario: Use number 1 first
- **WHEN** a person's queue is "GLM Coding Plan", "Claude Max 20x", "Copilot Business" and the first has room
- **THEN** a new conversation is served by "GLM Coding Plan"

#### Scenario: New gift joins the end
- **WHEN** Kenji says yes to Ben's ask and Ben's queue has 4 items
- **THEN** Kenji's gift is number 5 and the group's spare tokens become number 6

#### Scenario: Gift ends
- **WHEN** Tomás's gift to Ben ends
- **THEN** it leaves Ben's queue and the app shows "Tomás's gift on Copilot Business ended. It left your queue."

### Requirement: Reorder the queue
A person SHALL be able to move any item in their queue up or down. The first item cannot move up, the last movable item cannot move down, and the group's spare tokens SHALL stay last.

#### Scenario: Move a gift up
- **WHEN** Ben moves "Copilot Business" from number 3 to number 2
- **THEN** his next new conversation tries it before "Claude Max 20x"

### Requirement: Ask and answer notifications
The desktop app SHALL notify the owner of a new ask with "Yes, give N%", "Open" and "Later", where N is the asked amount capped by what the owner can give. It SHALL notify the asker of a yes with "{name} said yes. You get N% of {account} every {window}. It's number N in your queue." and of a no.

#### Scenario: Answer from the notification
- **WHEN** Priya asks Ben for 20% and Ben clicks "Yes, give 20%" in the notification
- **THEN** the gift is created without opening the app

#### Scenario: Said yes
- **WHEN** Kenji gives Ben 25% of "Gemini Pro" and it joins Ben's queue as number 5
- **THEN** Ben is notified "Kenji said yes" with "You get 25% of Gemini Pro every day. It's number 5 in your queue."

### Requirement: Gift almost gone notification
When a gift the user receives reaches 80% used in the current window, the desktop app SHALL notify the user once per window, if "Tokens someone gives you are almost gone" is turned on (off by default).

#### Scenario: Off by default
- **WHEN** a new user's gift is nearly used
- **THEN** no notification is shown until they turn the setting on

#### Scenario: Threshold reached once
- **WHEN** the setting is on and a 10% gift reaches 8% used in this window
- **THEN** one notification is shown, and none again until the next window

### Requirement: Gifts are audited
Every ask answer, gift creation, gift change and gift stop SHALL be written to the audit log with who, what, before and after.

#### Scenario: Gift stopped
- **WHEN** Ben stops Tomás's gift
- **THEN** the audit log records Ben, the account, the gift of 15% before and no gift after
