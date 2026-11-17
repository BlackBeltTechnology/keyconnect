# desktop-client Specification

## Purpose
Define the small background desktop app (Tauri 2 tray app) that gives everyone notifications and quick sharing actions in plain words, copied 1:1 from the approved app mockup, with no API keys, no tool setup and no admin screen.

## ADDED Requirements

### Requirement: Background tray app
The app SHALL live in the menu bar (system tray on Windows and Linux) with no dock window and SHALL open at login when "Open at login" is on. Clicking the tray icon MUST open a popover with Accounts and Asks tabs, the Asks tab showing the number of waiting asks. The footer MUST show the connection state and the server address.

#### Scenario: Waiting asks badge
- **WHEN** two people are waiting for an answer
- **THEN** the Asks tab shows the count 2 and the tray icon shows an indicator

#### Scenario: Connection footer
- **WHEN** the app is connected to keyconnect.example.com
- **THEN** the popover footer reads "Connected · keyconnect.example.com"

### Requirement: Tray menu
Right-clicking the tray icon SHALL show a menu with: People asking you (with count), Ask for tokens…, Connect an account…, Open metrics, API access, Settings… and Quit KeyConnect. Open metrics and API access MUST open those pages of the web client in the browser.

#### Scenario: API access from the tray
- **WHEN** the user chooses API access in the tray menu
- **THEN** the web client's API access page opens in the default browser

### Requirement: Setup wizard
On first run the app SHALL show a setup wizard with four steps: Server, Sign in, Notifications, Background. The server step accepts "Open in app" from the website or a typed server address. Sign in opens Keycloak in the system browser; the app never sees the password. "Run setup again" in Settings MUST restart the wizard at step 1.

#### Scenario: Sign in step
- **WHEN** the user clicks Sign in on step 2
- **THEN** the company sign-in opens in the browser and the app shows "Finish in your browser" with a Cancel button

#### Scenario: Finish setup
- **WHEN** the user clicks Done on the Background step
- **THEN** the popover opens on Accounts and the message "Setup done. KeyConnect is in the menu bar." appears

### Requirement: Generic installer, server from the user
The app SHALL contain no compiled server address, domain or group. It MUST get the server from the website's "Open in app" one-time code or from the address the user types once, and get group, accounts, models and rules from the server API.

#### Scenario: Open in app hand-off
- **WHEN** the user clicks "Open in app" on the website and the app redeems the one-time code within 60 seconds
- **THEN** the app connects to that server and is signed in as that user without typing an address

#### Scenario: Expired hand-off code
- **WHEN** the app tries to redeem an "Open in app" code after 60 seconds
- **THEN** the app is not signed in and asks the user to click "Open in app" again or enter the server address

### Requirement: Your accounts
Accounts SHALL list the user's own accounts, each with name, how it is shared in one line ("Only you use it", "Group can use it up to 60%", "Ana gets 10%"), the percent left, a usage bar labelled You, Your gifts and Group with "Others stop at N%", and "New tokens in <time>". An account whose login expired MUST show a "Sign in again" badge. With no accounts and no gifts it MUST show "No accounts yet." with one "Connect account" button.

#### Scenario: Shared account row
- **WHEN** the user owns a Claude account shared with the group up to 60% that is 35% used
- **THEN** the row shows "Group can use it up to 60%", "65% left" and a bar key with "Others stop at 60%"

#### Scenario: Expired login
- **WHEN** an own account's login can no longer be refreshed
- **THEN** its row shows the "Sign in again" badge instead of the sharing line

#### Scenario: New user
- **WHEN** a new user with no accounts and no gifts finishes setup
- **THEN** Accounts shows "No accounts yet. Connect a subscription you pay for, or ask someone in <group> for some of their tokens." and one "Connect account" button

### Requirement: Sharing controls per account
Expanding an own account SHALL show "Let my group use it", a "Don't let others go over" slider from 10% to the admin's highest limit (default 80%) in 5% steps with the live sentence "Others can use your tokens until N% are used. The other M% are always yours.", "Give away what I won't use", the gifts given with Stop, Disconnect and Save. Changes apply only on Save.

#### Scenario: Move the slider
- **WHEN** the user moves the slider to 70%
- **THEN** the sentence reads "Others can use your tokens until 70% are used. The other 30% are always yours."

#### Scenario: Slider maximum
- **WHEN** the admin's highest limit is 80%
- **THEN** the slider cannot be set above 80%

#### Scenario: Save
- **WHEN** the user turns on "Let my group use it" at 60% and clicks Save
- **THEN** the message "Saved. Others stop at 60% of <account>." appears

#### Scenario: Stop a gift
- **WHEN** the user clicks Stop next to "Ana · 10% every week"
- **THEN** the message "Ana no longer gets tokens from <account>" appears and the gift is removed

### Requirement: Tokens people give you
"People give you" SHALL list gifts the user receives with "<name> gives you N% every <window>", percent "left for you", a bar of the user's use of the gift (warning at 75% used, danger at 90%), "You used N% · new tokens in <time>" and "Ask for more".

#### Scenario: Nearly used gift
- **WHEN** the user has used 18% of a 20% gift
- **THEN** the gift bar uses the danger style

### Requirement: Your queue
"Your queue" SHALL show the order KeyConnect uses: the user's own accounts and gifts as numbered items, with "Group's spare tokens" always last and not movable. The user MUST be able to move any other item up or down. A newly approved gift MUST appear at the end marked New; an ended gift MUST leave the queue by itself.

#### Scenario: Reorder
- **WHEN** the user moves item 3 up
- **THEN** it becomes number 2 and the server uses the new order for the next request

#### Scenario: Gift ends
- **WHEN** a gift's duration runs out
- **THEN** it is removed from the queue and the message "<name>'s gift on <account> ended. It left your queue." appears

### Requirement: Ask someone for tokens
"Ask someone in <group>" SHALL list other accounts in the user's group with an "Ask <name>" button, disabled while the owner needs to sign in again, and an "Asked for N%" badge while an ask is pending. The ask sheet MUST offer "How much every <window>?" from 5% to the admin's biggest gift (default 50%) in 5% steps, "For how long?" (1 day, 1 week, Until stopped), an optional message, Cancel and Send.

#### Scenario: Send an ask
- **WHEN** the user asks Kenji for 20% for 1 week and clicks Send
- **THEN** the message "Sent. Kenji gets a notification." appears and the account shows "Asked for 20%"

#### Scenario: Owner needs sign-in
- **WHEN** the account owner's login has expired
- **THEN** the row says "<name> needs to sign in again" and "Ask <name>" is disabled

### Requirement: Answer asks
The Asks tab SHALL show "People asking you" as cards reading "<name> asks: can I get N% of your <account> every <window>?" with duration, age and optional message, a "Give <name>" slider from 5% to the room left under the limit, and "No thanks" and "Yes, give N%". "You asked" SHALL list the user's asks with Waiting, Said yes or Said no.

#### Scenario: Say yes with less
- **WHEN** Ana asks for 20% and the user sets the slider to 10% and clicks "Yes, give 10%"
- **THEN** the message "Ana now gets 10% of <account> every week" appears and the ask leaves the list

#### Scenario: Say no
- **WHEN** the user clicks "No thanks"
- **THEN** the message "Told Ana no, nicely" appears and the ask leaves the list

#### Scenario: Nobody asking
- **WHEN** there are no waiting asks
- **THEN** the section shows "Nobody is asking right now."

### Requirement: Connect a subscription
"Connect" SHALL open a sheet to pick a provider. For browser providers the app opens the authorize URL from `keyconnect-api` in the system browser, catches the redirect on the loopback port and posts the code to the server; device-code providers show the code; API key providers take a key. `keyconnect-api` runs the flow (subscription-accounts); the app MUST NOT exchange, refresh or keep provider tokens.

#### Scenario: Connect Claude
- **WHEN** the user picks Claude
- **THEN** the browser opens the Claude sign-in and the sheet says "KeyConnect stores the login on the server, never on this computer."

#### Scenario: Redirect goes to the server
- **WHEN** the provider redirects to the app's loopback port with an authorization code
- **THEN** the app posts the code to `keyconnect-api` and no provider token is written on the computer

#### Scenario: Connected
- **WHEN** the connection completes
- **THEN** the message "<provider> connected. Not shared until you choose." appears

### Requirement: System notifications
The app SHALL send system notifications for: someone asks for tokens (with "Yes, give N%", Open and Later), someone answers an ask ("<name> said yes. You get N% of <account> every <window>. It's number N in your queue."), a login about to expire (one click to sign in again) and tokens given to the user almost gone. Each type MUST be switchable in setup and Settings.

#### Scenario: Answer from the notification
- **WHEN** an ask notification shows and the user clicks "Yes, give 10%"
- **THEN** the gift is created without opening the popover

#### Scenario: Ask type turned off
- **WHEN** "Someone asks you for tokens" is off
- **THEN** new asks appear in the Asks tab but raise no system notification

### Requirement: Settings without keys or admin
Settings SHALL show the user's name, email, group (with "You see and share only inside your group") and an admin badge for admins, a link to "API key and tool setup" on the website, Open at login, Notifications, Run setup again, Theme, a link to "Usage metrics", the server address and Sign out. The app MUST NOT show API keys, set up tools, contain an admin screen or link to the LiteLLM admin site.

#### Scenario: Admin settings
- **WHEN** a user with the admin role opens Settings
- **THEN** an admin badge shows and there is no admin screen and no admin site link

#### Scenario: Sign out
- **WHEN** the user clicks Sign out
- **THEN** the app forgets the session and shows the setup wizard

### Requirement: Themes follow the system
The app SHALL default to the System theme: light or dark from the OS, and high contrast when the OS asks for more contrast, following live OS changes. Settings SHALL offer System, Light, Dark and High contrast, remembered on the device. Every screen MUST pass WCAG 2.2 AA in all three themes and use no em dashes in visible text.

#### Scenario: System dark
- **WHEN** the preference is System and the OS is in dark mode without more contrast
- **THEN** the dark theme is applied

#### Scenario: Pick high contrast
- **WHEN** the user selects High contrast in Settings
- **THEN** the high contrast theme applies and stays after the app restarts
