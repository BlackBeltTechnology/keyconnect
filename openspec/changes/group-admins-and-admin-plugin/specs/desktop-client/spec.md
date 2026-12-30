## MODIFIED Requirements

### Requirement: Your accounts
Accounts SHALL list the user's own accounts, each with name, how it is shared in one line ("Only you", "Group 60%", "Ana 10%"), the percent left, a usage bar labelled You, Your gifts and Group with "Others stop at N%", and "New tokens in <time>". When the group can use it and gifts exist, the line joins both, for example "Group 60% · Ana 10%". An account whose login expired MUST show a "Signed out" badge and a "Sign in again" button (desktop-client "Sign in again from the account row") and MUST keep its last known percent left and window bars with their reset lines, dimmed, with "Last known <time> ago".

#### Scenario: Shared account row
- **WHEN** the user owns a Claude account shared with the group up to 60% that is 35% used
- **THEN** the row shows "Group 60%", "65% left" and a bar key with "Others stop at 60%"

#### Scenario: Expired login
- **WHEN** an own account's login can no longer be refreshed
- **THEN** its row shows the "Signed out" badge instead of the sharing line and a "Sign in again" button
- **AND** the percent left and the window bars keep their last known values, dimmed, with "Last known 2 h ago" when the last usage was seen 2 hours ago

#### Scenario: Usage unknown
- **WHEN** an own shared account's usage snapshot is older than the freshness limit (quota)
- **THEN** its row shows "Usage unknown, shared use paused"
- **AND** the percent left and the bars keep the last known values (quota "Last known usage in the account views"), dimmed, with "Last known <time> ago"

#### Scenario: Refresh failing keeps usage
- **WHEN** an own account is in "refresh failing" and its weekly snapshot of 30% is 3 hours old
- **THEN** its row shows "70% left" and the weekly bar, dimmed, with "Last known 3 h ago"

#### Scenario: Reset passed since last seen
- **WHEN** the last known 5-hour window's reset time has passed
- **THEN** its line reads "5-hour · New tokens arrived" instead of a time

#### Scenario: Shared and gifted
- **WHEN** an own account is shared with the group up to 60% and gives Ana 10%
- **THEN** the row reads "Group 60% · Ana 10%"

### Requirement: Your queue
"Your queue" SHALL show the order KeyConnect uses as numbered items: own accounts first, then gifts in approval order,
then "Group's spare tokens". The user MUST be able to move any item up or down, including "Group's spare tokens" when the
group allows it (share-requests "Members may move the spare tokens"); when it does not, "Group's spare tokens" stays last
with no move buttons. Every move SHALL be saved at once, with no Save button. A newly connected own account MUST be
placed right after the last own account in the current order; a newly approved gift just before "Group's spare tokens"
when they are last, else at the end (share-requests "Your queue"), marked New.

#### Scenario: Reorder
- **WHEN** the user moves item 3 up
- **THEN** it becomes number 2, the order is saved without a Save button, and the server uses it for the next request

#### Scenario: Spare tokens moved first
- **WHEN** the queue is "Own A, Gift from Ana, Group's spare tokens" in a group that allows moving them, and the user moves "Group's spare tokens" up twice
- **THEN** the queue is "Group's spare tokens, Own A, Gift from Ana", and after the app is closed and opened again it is still in that order

#### Scenario: Group does not allow moving the spare tokens
- **WHEN** the realm admin turned off moving the spare tokens for the user's group
- **THEN** "Group's spare tokens" is last and has no move buttons, and an order the user saved with it elsewhere is shown with it last

#### Scenario: New gift placement
- **WHEN** the queue is "Group's spare tokens, Own A, Gift from Ana" and a gift from Kenji is approved
- **THEN** the queue becomes "Group's spare tokens, Own A, Gift from Ana, Gift from Kenji (New)"

#### Scenario: New own account after a reorder
- **WHEN** the queue is "Gift from Ana, Own A, Gift from Kenji, Group's spare tokens" and own account B is connected
- **THEN** the queue becomes "Gift from Ana, Own A, Own B, Gift from Kenji, Group's spare tokens"

#### Scenario: Move refused
- **WHEN** the server refuses a move (for example the queue changed on another device)
- **THEN** the app shows the server's order again and says "Your queue changed elsewhere. This is the current order."

### Requirement: Sharing controls per account
Expanding an own account SHALL show "Let my group use it", a "Don't let others go over" slider in 5% steps with the live
sentence "Others can use your tokens until N% are used. The other M% stay yours unless you give away what you won't
use.", "Give away what I won't use", the gifts given with Stop, and Disconnect. Each change SHALL be saved on its own,
with no Save button (desktop-client "Settings save as you change them").

#### Scenario: Move the slider
- **WHEN** the user moves the slider to 70%
- **THEN** the sentence reads "Others can use your tokens until 70% are used. The other 30% stay yours unless you give away what you won't use."

#### Scenario: Save
- **WHEN** the user turns on "Let my group use it" with the slider at 60%
- **THEN** the setting is saved without a Save button and "Saved" shows next to the switch

#### Scenario: Stop a gift
- **WHEN** the user clicks Stop next to "Ana · 10% every week"
- **THEN** the message "Ana no longer gets tokens from <account>" appears and the gift is removed

### Requirement: Ask someone for tokens
The Asks tab SHALL start with "Ask someone in <group>": other people's accounts in the user's group that are shared or
can take gifts, each titled with the account name, subtitled with the owner's first name, with an "Ask" button, or a
badge with the reason it cannot be asked ("Signed out" while the owner needs to sign in again, "Asked for N%" while an
ask is open). Accounts the user asked most recently SHALL come first, newest ask first; accounts never asked follow,
most room left first. The ask picker SHALL use the same order. The section head SHALL carry "+ Ask", which opens the ask
picker. With no such account the section shows "Nobody in <group> is sharing yet." and "+ Ask" is hidden. The list is
not on the Accounts tab.

#### Scenario: Send an ask
- **WHEN** the user clicks Ask on Kenji's account, sets 20% for 1 week and clicks Send
- **THEN** the message "Sent. Kenji gets a notification." appears, the row shows "Asked for 20%" and moves to the top

#### Scenario: Last asked first
- **WHEN** the user asked Gabor's "Anthropic" yesterday and Robert's "Rob Claude Ceges" an hour ago, and never asked "Rob Claude Private", which has the most room left
- **THEN** the list shows "Rob Claude Ceges", "Anthropic", then "Rob Claude Private"

#### Scenario: Owner needs sign-in
- **WHEN** the account owner's login has expired
- **THEN** the row shows the badge "Signed out" and no Ask button

#### Scenario: Nobody sharing
- **WHEN** no other member of the group has an account that is shared or can take gifts
- **THEN** the section shows "Nobody in team is sharing yet." and no "+ Ask"

### Requirement: Account card name
Each own account card SHALL show the account name as its title, under it the provider with its plan and the provider
email ("Claude · Max · ben@example.com") with the provider's initial as logo, and a rename button ("Rename <name>") that
turns the title into a text box: Enter or leaving the box saves, Escape cancels without hiding the popover, a refusal
keeps the box open with the server's message. There is no Save button. Other people's accounts SHALL show the provider
under the name, never the email.

#### Scenario: Inline rename
- **WHEN** Ben clicks "Rename Work", types " Home " and presses Enter
- **THEN** the account is renamed "Home" and "Saved" shows next to the name

#### Scenario: Rename saved on leaving the box
- **WHEN** Ben types "Home" in the rename box and clicks elsewhere in the popover
- **THEN** the account is renamed "Home"

### Requirement: Plan fee in the account settings
The expanded card of a subscription account SHALL offer "Plan fee per month (optional)". When the fee comes from the plan
the field is empty, its placeholder is the detected price and its hint "From your <plan> plan. Enter what you pay if it
differs."; an owner's fee shows with "Set by you. Clear it to use the plan's price.". The fee SHALL be saved when the user
leaves the field or presses Enter; clearing it returns to the plan's price.

#### Scenario: Plan fee
- **WHEN** Ben's Claude Max card shows the plan fee placeholder 100.00, he types 80 and leaves the field
- **THEN** the fee is $80, "Saved" shows next to the field, and Metrics show "for $80.00 fee"

### Requirement: Device label at sign-in
At sign-in the app SHALL send a device label, by default the computer name the OS shows to the user, which the user can
edit in Settings. The Settings field SHALL show the current label as its text (not as a greyed placeholder) on the normal
field background, and SHALL save it 1 second after the user stops typing or when they leave the field. The server shows
it in the web client's devices list. The label has 1 to 64 characters; an empty label falls back to the OS computer name.
An edit applies at the next sign-in.

#### Scenario: Default label shown as text
- **WHEN** the user opens Settings on a computer named "Botond's MacBook Pro" and never changed the label
- **THEN** the Device name field holds "Botond's MacBook Pro" as editable text, not as a placeholder

#### Scenario: Default label
- **WHEN** the app signs in on a computer named "work-laptop"
- **THEN** the web client's devices list shows "work-laptop" for that session

#### Scenario: Empty label
- **WHEN** the user clears the device label in Settings and signs in again on "work-laptop"
- **THEN** the devices list shows "work-laptop"

#### Scenario: Edit applies at next sign-in
- **WHEN** the user renames the label to "desk" while signed in
- **THEN** "Saved" shows next to the field, and the devices list keeps the old label until the app signs in again, then shows "desk"

## ADDED Requirements

### Requirement: Settings save as you change them
Every setting in the app SHALL be saved as the user changes it, with no Save button: a switch or slider when it is
released, a text field when the user presses Enter or leaves it (the device name also 1 second after typing stops). A
saved change SHALL show a quiet "Saved" next to the control for 2 seconds and no notification. A refused or failed save
SHALL put the control back to the stored value and show the reason next to it. Closing the popover SHALL NOT lose a
change that was already saved.

#### Scenario: Failed save
- **WHEN** the user moves the slider to 80% while the server is unreachable
- **THEN** the slider returns to its stored value and "Couldn't save. Check your connection." shows next to it

#### Scenario: Close right after a change
- **WHEN** the user turns on "Give away what I won't use" and closes the popover at once
- **THEN** opening the popover again shows the switch on

### Requirement: Sign in again from the account row
A `needs_login` own account SHALL show "Sign in again" on the row as its first action, under the name next to the
"Signed out" badge, visible without opening the row; Disconnect stays in the opened row. It SHALL start the login for that account (`POST /api/app/logins` with `account_id`)
in the Connect login sheet titled "Sign in again to <name>" (browser or device code). The "needs login" notification
click SHALL open this sheet.

#### Scenario: Button on the row
- **WHEN** Ben's account "Claude Max" needs sign-in and the Accounts tab shows it closed
- **THEN** the line under the name and provider shows the "Signed out" badge and a "Sign in again" button, the name and provider keep at most 2 lines, and Disconnect shows only after opening the row

#### Scenario: Last known usage while signed out
- **WHEN** "Claude Max" was last seen 2 hours ago at 42% left on its weekly window and now needs sign-in
- **THEN** the closed row still shows "42% left" and the weekly bar with its reset line, dimmed, and "Last known 2 h ago"

#### Scenario: Browser sign-in again
- **WHEN** Ben clicks "Sign in again" on "Claude Max"
- **THEN** the sheet "Sign in again to Claude Max" opens, the browser opens the Claude sign-in, and the app posts `account_id` with the login

#### Scenario: Device code sign-in again
- **WHEN** Ben clicks "Sign in again" on his GitHub Copilot account "Copilot"
- **THEN** the sheet "Sign in again to Copilot" shows the device code with "Copy and open"

#### Scenario: From the notification
- **WHEN** Ben clicks the "needs login" notification for "Claude Max" ("A login is about to expire. Click to sign in again.")
- **THEN** the popover opens with the sheet "Sign in again to Claude Max"

### Requirement: Sign in again outcomes
A completed sign-in again SHALL close the sheet, return the row to normal and show the quiet note "Signed in again.
Sharing and gifts are unchanged." A login as a different provider account SHALL show "Not signed in" with the server's
message and "Try again", and the account keeps its old login. Closing the sheet SHALL leave the account as it is (a
pending device code login is cancelled).

#### Scenario: Signed in again
- **WHEN** the login completes as the same provider account
- **THEN** the sheet closes, the row shows its sharing line and usage again, and "Signed in again. Sharing and gifts are unchanged." shows

#### Scenario: Different provider account
- **WHEN** Ben signs in with another Claude account
- **THEN** the sheet shows "Not signed in" and "This is a different account; connect it as a new account" with "Try again", and the row still shows "Signed out" and "Sign in again"

#### Scenario: Cancel
- **WHEN** Ben closes the sheet before finishing in the browser
- **THEN** the sheet closes, a pending device code login is cancelled, and the row still shows "Signed out" and "Sign in again"

### Requirement: Sign-in started on the website
The app SHALL accept `keyconnect://signin?server=<https address>&login=<id>` links and read only these two values. Signed
in to that server, it SHALL ask before it opens anything, naming the provider, the account, the group (or "All groups")
and the server. After "Continue" it SHALL open the provider's sign-in, catch its redirect and post it only to the server it
is signed in to. A failed start SHALL leave the sign-in open for pasting the address.

#### Scenario: Confirm on the app
- **WHEN** Ana starts "Team Claude" for "platform" on the website and the link opens her app on the same server
- **THEN** the app asks "Sign in to Claude?" with Team Claude, platform and the server, and the browser opens only after "Continue"

#### Scenario: Cancel in the app
- **WHEN** Ana clicks "Cancel"
- **THEN** no provider page opens and the website still offers "Paste the address instead"

### Requirement: Sign-in links to other servers
A sign-in link to a server the app never used SHALL be refused with a note, without contacting that server. A link to
another used server SHALL ask to switch first. An unanswered link SHALL be dropped after 10 minutes.

#### Scenario: Unknown server
- **WHEN** a link names a server the app never signed in to
- **THEN** the app shows a note that nothing was opened and sends no request to that server
