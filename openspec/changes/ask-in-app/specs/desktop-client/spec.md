# Spec Delta

## ADDED Requirements

### Requirement: Ask picker
"+ Ask" on the Asks tab SHALL open the sheet "Ask for tokens" built from the same picker component as "Connect an account": a "Search accounts" field (placeholder "Account, owner or provider") and a grid "Shared with you" with one button per askable account, titled with the account name and subtitled with the owner's first name. Accounts that cannot be asked stay in the grid, disabled, with the reason in the subtitle.

#### Scenario: No match
- **WHEN** the user types "zzz"
- **THEN** the grid is empty and the sheet shows "No shared account matches"

#### Scenario: Signed-out owner in the picker
- **WHEN** Priya's "GLM Coding Plan" needs a new sign-in
- **THEN** its button is disabled with the subtitle "Priya · signed out"

### Requirement: Ask picker search
The ask picker's search MUST match the account name, the owner's name and the provider name, case-insensitively.

#### Scenario: Search by owner
- **WHEN** the team shares "Claude1" (Ben), "GPT Team" and "Gemini" (Kenji) and the user types "kenji"
- **THEN** the grid shows "GPT Team" and "Gemini"

#### Scenario: Search by provider
- **WHEN** the user types "openai"
- **THEN** the grid shows "GPT Team"

### Requirement: Ask sheet after picking
Picking an account in the ask picker, or an account row's "Ask", SHALL show "Ask <first name>" with the account, "Every <window>" and its slider, "How long" (1 day, 1 week, Until stopped), "Message (optional)", Back (to the picker) and Send.

#### Scenario: Pick and ask
- **WHEN** the user picks "Claude1", sets 20%, 1 week, and clicks Send
- **THEN** the ask is sent and the app shows "Sent. Ben gets a notification."

#### Scenario: Back to the picker
- **WHEN** the user clicks Back on "Ask Ben"
- **THEN** the picker shows again with the search kept

### Requirement: Spare tokens contents in the queue
The group's spare tokens item SHALL open to list the accounts in it from the queue response (share-requests): account name, owner's first name and "<N>% for <group>", or a "Signed out" badge. It shows "<N> accounts" as its subtitle, stays last and cannot be moved.

#### Scenario: Open the spare tokens
- **WHEN** the user opens "Group's spare tokens" and the group shares Ben's "Claude1" with 54% left for the group and Priya's signed-out "GLM Coding Plan"
- **THEN** it lists "Claude1 · Ben · 54% for team" and "GLM Coding Plan · Priya · Signed out" with the subtitle "2 accounts"

### Requirement: Running low banner
When the queue item before the spare tokens with the most left has 15% or less left in its current window, Accounts SHALL show one line "<N>% left this <window>" with "Ask" (opens the ask picker) and a dismiss button. Dismissing hides it until that window resets.

#### Scenario: Low banner
- **WHEN** the user's only account has 8% left this week and nothing else is in the queue before the spare tokens
- **THEN** Accounts shows "8% left this week" with Ask and dismiss

#### Scenario: Dismissed
- **WHEN** the user dismisses the banner and usage drops to 5% the same week
- **THEN** the banner stays hidden until the week resets

### Requirement: Running low notifications
Under the notification type "Running low" (on by default) the app SHALL send at most one notification per window when the banner condition starts, "<N>% left this <window>" / "Ask someone in <group>?" with Ask and Later, and one when no queue item before the spare tokens has anything left, "Out of tokens" / "Using the group's spare tokens." with Ask. Ask opens the popover on the ask picker.

#### Scenario: One notification per window
- **WHEN** the same account drops from 12% to 8% left in the same week
- **THEN** only one "Running low" notification is sent that week

#### Scenario: Out of tokens
- **WHEN** every queue item before the spare tokens has 0% left
- **THEN** the notification "Out of tokens" / "Using the group's spare tokens." is sent once

#### Scenario: Switched off
- **WHEN** "Running low" is off
- **THEN** the banner still shows but no notification is sent

### Requirement: Big teams show the top three
The Asks tab list and the opened spare tokens SHALL show at most the 3 accounts with the most room, followed by "See all <N>" (opens the ask picker) or "<N> more" (opens the full spare tokens list, read-only, with the same search). The picker SHALL sort accounts by room, most first, unavailable ones last, show the owner and the percent as the subtitle ("Ben · 54%"), count them in its heading ("Shared with you · 23") and scroll its grid under the fixed search field.

#### Scenario: 23 shared accounts
- **WHEN** the user's team shares 23 accounts
- **THEN** the Asks tab shows the 3 with the most room and "See all 23"
- **AND** the picker lists all 23, most room first, under "Shared with you · 23"

#### Scenario: Spare tokens in a big team
- **WHEN** the spare tokens hold 23 accounts
- **THEN** opening them shows 3 and "20 more"

### Requirement: Ask-only groups in the picker
The ask picker SHALL show the home group's accounts under "Shared with you" first and each ask-only group's askable accounts in their own section "<group> · ask only", with the same search, sorting and limits. The Asks tab list and its "See all" count include them; the spare tokens never do.

#### Scenario: Ana's picker
- **WHEN** Ana (home "platform", ask-only "design") opens "Ask for tokens"
- **THEN** it shows "Shared with you" with "platform" accounts, then "design · ask only" with Kenji's "GPT Team"

#### Scenario: Search across sections
- **WHEN** Ana types "kenji"
- **THEN** only "design · ask only" with Kenji's accounts remains

### Requirement: More than one team without a home
When the user is in no team, or in more than one without a home team, the app SHALL show on Accounts "You're not in a team" or "You're in more than one team" / "Sharing is off until your admin sets one team as home.", hide asking, the queue, the spare tokens and the account list (those routes answer 403), and MUST NOT call them or show the server's 403 errors.

#### Scenario: Two teams, no home
- **WHEN** an admin adds Bob to a second team without setting his home team
- **THEN** Bob's app shows "You're in more than one team" and no Ask buttons, queue or spare tokens

#### Scenario: Home set
- **WHEN** the admin then sets Bob's home team
- **THEN** after the next refresh the notice is gone and Bob's picker shows the other team as ask only

## MODIFIED Requirements

### Requirement: Your accounts
Accounts SHALL list the user's own accounts, each with name, how it is shared in one line ("Only you", "Group 60%", "Ana 10%"), the percent left, a usage bar labelled You, Your gifts and Group with "Others stop at N%", and "New tokens in <time>". When the group can use it and gifts exist, the line joins both, for example "Group 60% · Ana 10%". An account whose login expired MUST show a "Sign in again" badge.

#### Scenario: Shared account row
- **WHEN** the user owns a Claude account shared with the group up to 60% that is 35% used
- **THEN** the row shows "Group 60%", "65% left" and a bar key with "Others stop at 60%"

#### Scenario: Expired login
- **WHEN** an own account's login can no longer be refreshed
- **THEN** its row shows the "Sign in again" badge instead of the sharing line

#### Scenario: Usage unknown
- **WHEN** an own shared account's usage snapshot is older than the freshness limit (quota)
- **THEN** its row shows "Usage unknown, shared use paused"

#### Scenario: Shared and gifted
- **WHEN** an own account is shared with the group up to 60% and gives Ana 10%
- **THEN** the row reads "Group 60% · Ana 10%"

### Requirement: No accounts yet
With no own accounts and no gifts received, Accounts SHALL show "Your queue" with the group's spare tokens opened (see "Spare tokens contents in the queue") and the buttons "Ask for tokens" and "Connect". When the spare tokens list no account, it SHALL show "No accounts yet." with the same two buttons.

#### Scenario: New user
- **WHEN** Bob has no accounts and no gifts, and Ben shares "Claude1" with the group
- **THEN** Accounts shows the queue with "Group's spare tokens" listing "Claude1 · Ben" and the buttons "Ask for tokens" and "Connect"

#### Scenario: Nobody shares
- **WHEN** a new user with no accounts and no gifts is in a group where nobody shares
- **THEN** Accounts shows "No accounts yet." with "Ask for tokens" and "Connect"

### Requirement: Short queue text
The queue SHALL carry no explanatory line; its numbers show the order (the old "When one runs out, KeyConnect moves to the next" text stays only as the card's tooltip). Each item SHALL be titled with the account name and carry a short subtitle: "Your account", "Gift from <first name>" plus " · until <weekday>" (or " · until <month day>" a week or more away) when the gift ends, and "<N> accounts" for the spare tokens. No usage text and no em-dashes.

#### Scenario: Short queue text
- **WHEN** Ana's queue holds her "Claude" (never used yet), Ben's gift "Work" ending on Friday and the spare tokens with two accounts
- **THEN** it shows the subtitles "Your account", "Gift from Ben · until Fri" and "2 accounts"
- **AND** no "Used top to bottom." or "usage shows after your first request" text appears

### Requirement: Ask someone for tokens
The Asks tab SHALL start with "Ask someone in <group>": other people's accounts in the user's group that are shared or can take gifts, each titled with the account name, subtitled with the owner's first name, with an "Ask" button, or a badge with the reason it cannot be asked ("Signed out" while the owner needs to sign in again, "Asked for N%" while an ask is open). The section head SHALL carry "+ Ask", which opens the ask picker. With no such account the section shows "Nobody in <group> is sharing yet." and "+ Ask" is hidden. The list is not on the Accounts tab.

#### Scenario: Send an ask
- **WHEN** the user clicks Ask on Kenji's account, sets 20% for 1 week and clicks Send
- **THEN** the message "Sent. Kenji gets a notification." appears and the row shows "Asked for 20%"

#### Scenario: Owner needs sign-in
- **WHEN** the account owner's login has expired
- **THEN** the row shows the badge "Signed out" and no Ask button

#### Scenario: Nobody sharing
- **WHEN** no other member of the group has an account that is shared or can take gifts
- **THEN** the section shows "Nobody in team is sharing yet." and no "+ Ask"

### Requirement: Answer asks
The Asks tab SHALL show "People asking you" as cards reading "<name> asks: can I get N% of your <account> every <window>?" with duration, age and optional message, a "Give <name>" slider from 5% to the smaller of the group's biggest gift and the limit minus gifts already given, and "No thanks" and "Yes, give N%". "You asked" SHALL list the user's asks with Waiting, Said yes or Said no. Each of the two sections SHALL be hidden while it has nothing to show.

#### Scenario: Say yes with less
- **WHEN** Ana asks for 20% and the user sets the slider to 10% and clicks "Yes, give 10%"
- **THEN** the message "Ana now gets 10% of <account> every week" appears and the ask leaves the list

#### Scenario: Slider maximum
- **WHEN** the limit is 80%, gifts already given total 10% and the biggest gift is 50%
- **THEN** the "Give <name>" slider cannot be set above 50%

#### Scenario: Say no
- **WHEN** the user clicks "No thanks"
- **THEN** the message "Told Ana no, nicely" appears and the ask leaves the list

#### Scenario: Nobody asking
- **WHEN** there are no waiting asks and the user has asked nobody
- **THEN** neither "People asking you" nor "You asked" is shown

### Requirement: System notifications
The app SHALL send system notifications for: someone asks for tokens (with "Yes, give N%", Open and Later), someone answers an ask ("<name> said yes. You get N% of <account> every <window>. It's number N in your queue."), a login about to expire (one click to sign in again), tokens given to the user almost gone, and running low (see "Running low notifications"). Each type MUST be switchable in setup and Settings.

#### Scenario: Answer from the notification
- **WHEN** an ask notification shows and the user clicks "Yes, give 10%"
- **THEN** the server checks the room and the gift is created without opening the popover

#### Scenario: No room when answering from the notification
- **WHEN** the user clicks "Yes, give 10%" in a notification and the room left is below 5%
- **THEN** no gift is created and the notification shows "Not enough room left to give"

#### Scenario: Ask type turned off
- **WHEN** "Someone asks you for tokens" is off
- **THEN** new asks appear in the Asks tab but raise no system notification

#### Scenario: Running low type turned off
- **WHEN** "Running low" is off
- **THEN** no running-low or out-of-tokens notification is sent

### Requirement: Ask limits shown in the app
The app SHALL replace an account's "Ask" button with the reason when an ask is not allowed (share-requests): an open ask on that account ("Asked for N%"), a "No thanks" on that account less than 24 hours ago, 5 open asks already, an account paused by an admin ("Paused by an admin"), an account whose refresh is failing ("Not available right now") or under 5% room ("Not enough room to ask"). In the ask picker the same accounts are disabled with the reason as subtitle.

#### Scenario: Ask already open
- **WHEN** the user has an open ask for 20% on Kenji's account
- **THEN** the account shows "Asked for 20%" instead of "Ask"

#### Scenario: Five open asks
- **WHEN** the user has 5 open asks
- **THEN** no account can be asked and "+ Ask" shows "You have 5 open asks. Wait for an answer first."

#### Scenario: Account paused by an admin
- **WHEN** an admin has paused Kenji's account
- **THEN** the account shows "Paused by an admin" instead of "Ask"

#### Scenario: Refresh failing
- **WHEN** Kenji's account is in the "refresh failing" state
- **THEN** the account shows "Not available right now" instead of "Ask"
