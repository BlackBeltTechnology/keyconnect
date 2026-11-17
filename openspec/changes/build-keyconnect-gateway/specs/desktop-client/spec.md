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

#### Scenario: Open metrics from the tray
- **WHEN** the user chooses Open metrics in the tray menu
- **THEN** the web client's `/metrics` page opens in the default browser

### Requirement: Setup wizard
On first run the app SHALL show a setup wizard with four steps: Server, Sign in, Notifications, Background. The server step accepts the server address from the website's "Open in app" link or a typed server address. "Run setup again" in Settings MUST restart the wizard at step 1.

#### Scenario: Sign in step
- **WHEN** the user clicks Sign in on step 2
- **THEN** the company sign-in opens in the browser and the app shows "Finish in your browser" with a Cancel button

#### Scenario: Finish setup
- **WHEN** the user clicks Done on the Background step
- **THEN** the popover opens on Accounts and the message "Setup done. KeyConnect is in the menu bar." appears

### Requirement: Generic installer, server from the user
The app SHALL contain no compiled server address, domain or group. It MUST get the server address from the website's "Open in app" link or from the address the user types once, and get group, accounts, models and rules from the server API.

#### Scenario: Typed server address
- **WHEN** the user types `keyconnect.example.com` on the Server step
- **THEN** the app uses `https://keyconnect.example.com` for every server call

### Requirement: Open in app link needs confirmation
The app SHALL accept `keyconnect://open?server=<https address>` links and read only the server address from them. On the first use of a server the app MUST show that server's host name and ask the user to confirm before connecting. A link to a non-HTTPS address MUST be refused.

#### Scenario: First Open in app
- **WHEN** the app receives `keyconnect://open?server=https://keyconnect.example.com` for a server it has never used
- **THEN** it shows "Connect to keyconnect.example.com?" and connects only after the user confirms

#### Scenario: Plain HTTP link
- **WHEN** the app receives `keyconnect://open?server=http://keyconnect.example.com`
- **THEN** it refuses the link and does not contact that address

### Requirement: Own sign-in with Keycloak PKCE
The app SHALL sign in as a public Keycloak client using authorization code with PKCE in the system browser; the app never sees the password. The app MUST call the server API with the Keycloak access token as a bearer token, without cookies or CSRF tokens (web-security).

#### Scenario: Browser already signed in
- **WHEN** the user confirms the server and the system browser already has a Keycloak session for it
- **THEN** the sign-in completes without asking for a password and the app is signed in as that user

#### Scenario: Bearer token on API calls
- **WHEN** the signed-in app requests `/api/accounts`
- **THEN** the request carries `Authorization: Bearer <access token>` and no session cookie

### Requirement: Live notifications from the server
The app SHALL receive server events over SSE at `/api/events` with its bearer token, resume with `Last-Event-ID` after a reconnect and receive undelivered events kept up to 14 days. While SSE is down the app MUST poll `/api/events?since=<last id>` every 60 seconds.

#### Scenario: Reconnect after sleep
- **WHEN** the computer wakes after 3 days asleep and the app reconnects with `Last-Event-ID: 41`
- **THEN** the app receives every event after 41 created in those 3 days

#### Scenario: SSE blocked
- **WHEN** the SSE connection fails
- **THEN** the app calls `/api/events?since=<last id>` every 60 seconds until SSE works again

### Requirement: Your accounts
Accounts SHALL list the user's own accounts, each with name, how it is shared in one line ("Only you use it", "Group can use it up to 60%", "Ana gets 10%"), the percent left, a usage bar labelled You, Your gifts and Group with "Others stop at N%", and "New tokens in <time>". An account whose login expired MUST show a "Sign in again" badge.

#### Scenario: Shared account row
- **WHEN** the user owns a Claude account shared with the group up to 60% that is 35% used
- **THEN** the row shows "Group can use it up to 60%", "65% left" and a bar key with "Others stop at 60%"

#### Scenario: Expired login
- **WHEN** an own account's login can no longer be refreshed
- **THEN** its row shows the "Sign in again" badge instead of the sharing line

### Requirement: No accounts yet
With no own accounts and no gifts received, Accounts SHALL show "No accounts yet. Connect a subscription you pay for, or ask someone in <group> for some of their tokens." with one "Connect account" button.

#### Scenario: New user
- **WHEN** a new user with no accounts and no gifts finishes setup
- **THEN** Accounts shows "No accounts yet. Connect a subscription you pay for, or ask someone in <group> for some of their tokens." and one "Connect account" button

### Requirement: Sharing controls per account
Expanding an own account SHALL show "Let my group use it", a "Don't let others go over" slider in 5% steps with the live sentence "Others can use your tokens until N% are used. The other M% stay yours unless you give away what you won't use.", "Give away what I won't use", the gifts given with Stop, Disconnect and Save. Changes apply only on Save.

#### Scenario: Move the slider
- **WHEN** the user moves the slider to 70%
- **THEN** the sentence reads "Others can use your tokens until 70% are used. The other 30% stay yours unless you give away what you won't use."

#### Scenario: Save
- **WHEN** the user turns on "Let my group use it" at 60% and clicks Save
- **THEN** the message "Saved. Others stop at 60% of <account>." appears

#### Scenario: Stop a gift
- **WHEN** the user clicks Stop next to "Ana · 10% every week"
- **THEN** the message "Ana no longer gets tokens from <account>" appears and the gift is removed

### Requirement: Sharing slider bounds
The "Don't let others go over" slider SHALL range from the larger of 10% and the sum of active gifts on the account rounded up to 5%, to the admin's highest limit (default 80%). For rate-limited and unlimited accounts the app MUST show only "Let my group use it", with no slider and no gifts (quota).

#### Scenario: Slider maximum
- **WHEN** the admin's highest limit is 80%
- **THEN** the slider cannot be set above 80%

#### Scenario: Gifts raise the minimum
- **WHEN** the account has active gifts of 10% and 12%
- **THEN** the slider cannot be set below 25%

#### Scenario: Unlimited account
- **WHEN** the user expands an own account of plan type unlimited
- **THEN** only "Let my group use it" is shown and there is no slider and no gift list

### Requirement: Tokens people give you
"People give you" SHALL list gifts the user receives with "<name> gives you N% every <window>", naming the account's longest window, percent "left for you", a bar of the user's use of the gift (warning at 75% used, danger at 90%), "You used N% · new tokens in <time>" and "Ask for more".

#### Scenario: Nearly used gift
- **WHEN** the user has used 18% of a 20% gift
- **THEN** the gift bar uses the danger style

#### Scenario: Claude gift label
- **WHEN** Kenji gives the user 10% of a Claude account with a 5-hour and a weekly window
- **THEN** the row reads "Kenji gives you 10% every week"

### Requirement: Your queue
"Your queue" SHALL show the order KeyConnect uses as numbered items: own accounts first, then gifts in approval order, with "Group's spare tokens" always last and not movable. The user MUST be able to move any other item up or down. A newly connected own account MUST be added at the end of the own accounts; a newly approved gift at the end of the gifts, marked New.

#### Scenario: Reorder
- **WHEN** the user moves item 3 up
- **THEN** it becomes number 2 and the server uses the new order for the next request

#### Scenario: New gift placement
- **WHEN** the queue is "Own A, Gift from Ana, Group's spare tokens" and a gift from Kenji is approved
- **THEN** the queue becomes "Own A, Gift from Ana, Gift from Kenji (New), Group's spare tokens"

### Requirement: Ended gifts leave the queue
An ended gift SHALL leave the queue by itself and the app MUST tell the user.

#### Scenario: Gift ends
- **WHEN** a gift's duration runs out
- **THEN** it is removed from the queue and the message "<name>'s gift on <account> ended. It left your queue." appears

### Requirement: Ask someone for tokens
"Ask someone in <group>" SHALL list other people's accounts in the user's group that are shared or can take gifts, each with an "Ask <name>" button, disabled while the owner needs to sign in again. The ask sheet MUST offer "How much every <window>?" from 5% to the admin's biggest gift (default 50%) in 5% steps, "For how long?" (1 day, 1 week, Until stopped), an optional message, Cancel and Send.

#### Scenario: Send an ask
- **WHEN** the user asks Kenji for 20% for 1 week and clicks Send
- **THEN** the message "Sent. Kenji gets a notification." appears and the account shows "Asked for 20%"

#### Scenario: Owner needs sign-in
- **WHEN** the account owner's login has expired
- **THEN** the row says "<name> needs to sign in again" and "Ask <name>" is disabled

### Requirement: Ask limits shown in the app
The app SHALL disable "Ask <name>" and show the reason when an ask is not allowed (share-requests): an open ask on that account ("Asked for N%"), a "No thanks" on that account less than 24 hours ago, or 5 open asks already.

#### Scenario: Ask already open
- **WHEN** the user has an open ask for 20% on Kenji's account
- **THEN** the account shows "Asked for 20%" and "Ask Kenji" is disabled

#### Scenario: Five open asks
- **WHEN** the user has 5 open asks
- **THEN** every "Ask <name>" button is disabled with "You have 5 open asks. Wait for an answer first."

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

### Requirement: Not enough room to give
When the room left under the account's limit is below 5%, the ask card SHALL disable the Yes button and show "Not enough room left to give". The server checks the room again when the answer is saved (share-requests).

#### Scenario: Room below 5%
- **WHEN** an account has a 60% limit and active gifts totalling 57%
- **THEN** the ask card shows "Not enough room left to give" and the Yes button is disabled

### Requirement: Connect a subscription
"Connect" SHALL open a sheet to pick a provider. For browser providers the app opens the authorize URL from `keyconnect-api` in the system browser, catches the redirect on the loopback port and posts the full redirect URL to the server; device-code providers show the code; API key providers take a key. `keyconnect-api` runs the flow (subscription-accounts); the app MUST NOT exchange, refresh or keep provider tokens.

#### Scenario: Connect Claude
- **WHEN** the user picks Claude
- **THEN** the browser opens the Claude sign-in and the sheet says "KeyConnect stores the login on the server, never on this computer."

#### Scenario: Redirect goes to the server
- **WHEN** the provider redirects to the app's loopback port with an authorization code
- **THEN** the app posts the full redirect URL to `keyconnect-api` and no provider token is written on the computer

#### Scenario: Connected
- **WHEN** the connection completes
- **THEN** the message "<provider> connected. Not shared until you choose." appears

### Requirement: Loopback port in use
When the provider's fixed loopback port is taken by another program, the app SHALL show "Port N is in use by another program" and offer device code sign-in where the provider supports it.

#### Scenario: Port busy
- **WHEN** the user picks a provider whose loopback port 1455 is already in use
- **THEN** the sheet shows "Port 1455 is in use by another program" and, if the provider supports device code, a "Use a code instead" option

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
- **WHEN** a user with the `keyconnect-admin` role opens Settings
- **THEN** an admin badge shows and there is no admin screen and no admin site link

#### Scenario: Sign out
- **WHEN** the user clicks Sign out
- **THEN** the app ends its Keycloak session, forgets its tokens and shows the setup wizard

### Requirement: App self-update
The app SHALL update itself with the Tauri updater from the server it is connected to on macOS, Windows and AppImage, installing only a manifest whose signature verifies (release-deployment). Installs from .deb or .rpm MUST NOT self-update and SHALL show "Update available, download from the Desktop app page".

#### Scenario: AppImage update
- **WHEN** the server offers 0.9.1 with a valid signature and the AppImage at 0.9.0 checks for updates
- **THEN** the app downloads and installs 0.9.1

#### Scenario: Installed from .deb
- **WHEN** the server offers 0.9.1 and the app was installed from a .deb at 0.9.0
- **THEN** the app shows "Update available, download from the Desktop app page" and installs nothing

### Requirement: No downgrade through the updater
The app SHALL refuse an update manifest whose version is lower than the installed version, even when its signature verifies.

#### Scenario: Server rolled back
- **WHEN** the installed app is 0.9.1 and the server's manifest offers 0.9.0
- **THEN** the app installs nothing and stays on 0.9.1

### Requirement: Server API compatibility
The app SHALL read `X-KeyConnect-API: <major.minor>` from every server response and `minAppVersion` from the server. An app newer than the server MUST keep working when the API major matches; when the major differs it SHALL show "Your server is older than this app". An app older than `minAppVersion` MUST ask to update.

#### Scenario: Same major
- **WHEN** the app speaks API 1.3 and the server answers with `X-KeyConnect-API: 1.2`
- **THEN** the app works normally

#### Scenario: Server major is older
- **WHEN** the app speaks API 2.0 and the server answers with `X-KeyConnect-API: 1.4`
- **THEN** the app shows "Your server is older than this app"

### Requirement: Themes follow the system
The app SHALL default to the System theme: light or dark from the OS, and high contrast when the OS asks for more contrast, following live OS changes. Settings SHALL offer System, Light, Dark and High contrast, remembered on the device. Every screen MUST pass WCAG 2.2 AA in all three themes and use no em dashes in visible text.

#### Scenario: System dark
- **WHEN** the preference is System and the OS is in dark mode without more contrast
- **THEN** the dark theme is applied

#### Scenario: Pick high contrast
- **WHEN** the user selects High contrast in Settings
- **THEN** the high contrast theme applies and stays after the app restarts

### Requirement: Desktop verification split
CI SHALL build and sign the app for every platform, run a startup smoke test of each build, and test the bundled web view in a browser. Tray, popover and system notification behaviour SHALL be verified with a manual checklist on macOS, Windows and Linux before each release.

#### Scenario: Release checklist
- **WHEN** a release candidate is built
- **THEN** CI reports build, signing and startup smoke results per platform and the release is blocked until the per-OS tray and notification checklist is signed off
