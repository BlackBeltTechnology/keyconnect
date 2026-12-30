# desktop-client Specification

## Purpose
Define the small background desktop app (Tauri 2 tray app) that gives everyone notifications and quick sharing actions in plain words, copied 1:1 from the approved app mockup, with no API keys, no tool setup and no admin screen.

## Requirements

### Requirement: Background tray app
The app SHALL live in the menu bar (system tray on Windows and Linux) with no dock window and SHALL open at login when "Open at login" is on. Clicking the tray icon MUST open a popover with Accounts and Asks tabs, the Asks tab showing the number of waiting asks. The footer MUST show the connection state and the server address.

#### Scenario: Waiting asks badge
- **WHEN** two people are waiting for an answer
- **THEN** the Asks tab shows the count 2 and the tray icon shows an indicator

#### Scenario: Connection footer
- **WHEN** the app is connected to keyconnect.example.com
- **THEN** the popover footer reads "Connected · keyconnect.example.com"

### Requirement: Popover look per platform
The popover SHALL look native per platform. macOS: a native NSPopover (arrow at the menu-bar icon, system material, shadow, animation). Windows 11: a flyout at the tray icon, off the taskbar on any edge, rounded, Mica (Acrylic fallback), opaque on Windows 10, short slide. Ubuntu GNOME: a rounded panel with shadow under the tray icon (centred on the pointer where the tray was clicked, on that pointer's monitor, just below the top bar and inside the work area; top right under the top bar when the pointer position is unknown), closed by Escape and focus loss. The tray icon is the KeyConnect key. All themes MUST keep WCAG 2.2 AA.

#### Scenario: Arrow under the menu-bar icon
- **WHEN** the user clicks the KeyConnect key icon in the macOS menu bar
- **THEN** a native popover opens under the icon with its arrow pointing at it

#### Scenario: Key icon follows the menu bar
- **WHEN** the macOS menu bar is dark
- **THEN** the key icon is drawn light, as a template image tinted by the system

#### Scenario: Taskbar at the top
- **WHEN** the Windows taskbar is at the top of the screen and the user clicks the tray icon
- **THEN** the flyout opens at the tray icon just below the taskbar, inside the work area

#### Scenario: GNOME panel from the tray menu
- **WHEN** the user chooses Open KeyConnect in the tray menu on Ubuntu GNOME with the KeyConnect icon in the middle of the top bar's right side
- **THEN** the panel opens under the icon, just below the top bar, not at the opposite side of the screen
- **AND** pressing Escape or clicking another window closes it

#### Scenario: Icon near the screen edge
- **WHEN** the KeyConnect icon is the rightmost tray icon and the panel is wider than the space to its right
- **THEN** the panel is moved left so it stays fully inside the work area

#### Scenario: Two monitors
- **WHEN** the top bar with the tray is on the left of two monitors and the user opens the panel from it
- **THEN** the panel opens on the left monitor under the icon, not on the other monitor

#### Scenario: Wayland without XWayland
- **WHEN** the GNOME session runs Wayland without XWayland
- **THEN** the panel opens centred on the screen

### Requirement: Connection state in the footer
The popover footer SHALL read "Connected · <host>" while the app reached the server in the last 60 seconds, by the event stream or by a poll, "Reconnecting… · <host>" when neither worked for 60 seconds, and "Signed out" when the app has no session.

#### Scenario: Stream down, polling works
- **WHEN** the SSE stream to keyconnect.example.com is down and polling succeeds
- **THEN** the footer reads "Connected · keyconnect.example.com"

#### Scenario: Server unreachable
- **WHEN** neither the stream nor polling has reached keyconnect.example.com for 60 seconds
- **THEN** the footer reads "Reconnecting… · keyconnect.example.com"

### Requirement: Tray menu
Right-clicking the tray icon SHALL show a menu with: People asking you (with count), Ask for tokens…, Connect an account…, Open metrics, API access, Settings… and Quit KeyConnect. Open metrics and API access MUST open those pages of the web client in the browser. While the setup wizard or the sign-in screen shows, People asking you, Ask for tokens…, Connect an account… and Settings… MUST be disabled and MUST NOT leave it. Open metrics and API access MUST be enabled only when a server is stored.

#### Scenario: API access from the tray
- **WHEN** the user chooses API access in the tray menu
- **THEN** the web client's API access page opens in the default browser

#### Scenario: Open metrics from the tray
- **WHEN** the user chooses Open metrics in the tray menu
- **THEN** the web client's `/metrics` page opens in the default browser

#### Scenario: First run before a server is stored
- **WHEN** the setup wizard is on the Server step with no server stored and the user right-clicks the tray icon
- **THEN** People asking you, Ask for tokens…, Connect an account…, Open metrics, API access and Settings… are disabled, and Quit KeyConnect is enabled

#### Scenario: First run after the server is stored
- **WHEN** the setup wizard has stored keyconnect.example.com on the Server step but is not finished, and the user right-clicks the tray icon
- **THEN** Open metrics and API access are enabled, and People asking you, Ask for tokens…, Connect an account… and Settings… are disabled

#### Scenario: Signed out after setup
- **WHEN** the app shows "Sign in to KeyConnect" for the stored server keyconnect.example.com
- **THEN** the tray menu has Open metrics and API access enabled, and People asking you, Ask for tokens…, Connect an account… and Settings… disabled

#### Scenario: Setup done
- **WHEN** the wizard was finished and the user is signed in
- **THEN** every tray menu item is enabled

#### Scenario: A screen request during setup keeps the wizard
- **WHEN** the app shows the setup wizard and a request to open Settings, Asks, Ask for tokens or Connect an account reaches the app window (for example from a tray menu built before the state was known)
- **THEN** the window stays on the setup wizard and no Back button leads to Accounts

#### Scenario: Open KeyConnect during setup on Linux
- **WHEN** on Linux the user chooses Open KeyConnect in the tray menu before the wizard is finished
- **THEN** the popover opens on the setup wizard

### Requirement: Setup wizard
On first run without an address from the installer's name the app SHALL show a setup wizard with two steps: Server, Sign in. The server step accepts the server address from the website's "Open in app" link or a typed server address; Connect on "Connect to <host>?" MUST start the sign-in without another click. A completed sign-in SHALL finish setup: the app opens on Accounts and asks nothing more. Notifications and Open at login keep their defaults and MUST stay reachable in Settings. "Run setup again" in Settings MUST restart the wizard at step 1 with the stored server address filled in. A typed address SHALL survive quitting the app before the first sign-in finishes; it only fills the field again. The Sign in step SHALL show the server.

#### Scenario: Sign in step
- **WHEN** the user clicks Sign in on step 2
- **THEN** the company sign-in opens in the browser and the app shows "Finish in your browser" with a Cancel button

#### Scenario: Finish setup
- **WHEN** the first sign-in on this computer is complete
- **THEN** the popover opens on Accounts with "Connected" in the footer and the message "Setup done. KeyConnect is in the menu bar." appears

#### Scenario: Quit before the first sign-in
- **WHEN** a user types `keyconnect.example.com`, clicks Continue, quits the app and starts it again
- **THEN** the Server step shows the address

#### Scenario: Run setup again
- **WHEN** a user signed in to `https://keyconnect.example.com` clicks "Run setup again"
- **THEN** the wizard opens on the Server step with `https://keyconnect.example.com` in the address field

### Requirement: Generic installer, server from the user
The app SHALL contain no compiled server address, domain or group. It MUST get the server address from the name of the installer the
website offered, from the website's "Open in app" link or from the address the user types once, and get group, accounts, models and
rules from the server API. An address from an installer's name SHALL only be a suggestion: https only, used only while the app knows no
server, shown to the user before the browser opens, and never opening the browser by itself.

#### Scenario: Installer from the website
- **WHEN** Ana installs `KeyConnect-0.5.0-arm64@kc.example.com.dmg` and starts the app for the first time
- **THEN** the app shows kc.example.com with "Sign in", and after the browser sign-in it is connected without an address being typed

#### Scenario: Installer from GitHub
- **WHEN** the installer's name carries no address
- **THEN** the app asks for the server address

#### Scenario: Hostile name
- **WHEN** a file in Downloads is named `KeyConnect-9.9.9-x64@http,evil.exe` or names an address with a path or credentials
- **THEN** the app ignores it and asks for the server address

#### Scenario: Typed server address
- **WHEN** the user types `keyconnect.example.com` on the Server step
- **THEN** the app uses `https://keyconnect.example.com` for every server call

#### Scenario: Another server than the installer's
- **WHEN** the first screen shows kc.example.com and the user clicks "Other server"
- **THEN** the app asks for the server address, and Back returns to kc.example.com

#### Scenario: Nothing before the click
- **WHEN** the app starts for the first time and finds an address in an installer's name
- **THEN** it opens no browser and makes no request to that address until the user clicks Sign in

### Requirement: Typed server address rules
A typed server address without a scheme SHALL get `https://`. An `http://` address MUST be refused. The port SHALL be kept, any path and trailing slash dropped and the host lowercased.

#### Scenario: Address with port, path and capitals
- **WHEN** the user types `KeyConnect.Example.com:8443/metrics/`
- **THEN** the app uses `https://keyconnect.example.com:8443` for every server call

#### Scenario: Typed plain HTTP
- **WHEN** the user types `http://keyconnect.example.com`
- **THEN** the app refuses the address and does not contact it

### Requirement: Server discovery before sign-in
Before sign-in the app SHALL read the public `/api/public/config` of the server (Keycloak issuer, client ids, `minAppVersion`, API version and feature flags) and use that issuer and the desktop client id for sign-in. The app MUST accept the config only if the issuer is `https://<same host>/auth/...`, the same origin as the server address, and MUST use only the features the server lists. When a server cannot be used, the app SHALL say why: address not found, no answer, certificate not trusted, no KeyConnect server there, another address, or the server's error.

#### Scenario: Config read on connect
- **WHEN** the user confirms `https://keyconnect.example.com`
- **THEN** the app requests `https://keyconnect.example.com/api/public/config` without a token and starts sign-in at the issuer it returns

#### Scenario: Feature not listed
- **WHEN** the app supports a feature flag that the server's config does not list
- **THEN** the app hides that feature and makes no call for it

#### Scenario: Issuer on another host
- **WHEN** `https://keyconnect.example.com/api/public/config` returns the issuer `https://login.other.example/auth/realms/keyconnect`
- **THEN** the app refuses the config, starts no sign-in and says that the server uses another address

#### Scenario: Wrong address
- **WHEN** the user types an address that does not exist, one of another website, or one with an untrusted certificate
- **THEN** the app says "Address not found…", "There is no KeyConnect server at this address." or "This computer does not trust the server's certificate…"

### Requirement: Open in app link needs confirmation
The app SHALL accept `keyconnect://open?server=<https address>` links and read only the server address and the optional `who` code from them. On the first use of a server the app MUST show that server's host name and ask the user to confirm before connecting; while an account is active this is the "Switch to <host>?" prompt ("Switching to another server"), not a second prompt. A server the app has signed in to SHALL be remembered as used, so a later link to it while no account is active connects without asking again. A link to a non-HTTPS address MUST be refused. When the code belongs to another person than the active account on that server, the app SHALL say whose account is open and offer to switch to the other person's account, or to add it; it MUST NOT switch by itself.

#### Scenario: First Open in app
- **WHEN** the app receives `keyconnect://open?server=https://keyconnect.example.com` for a server it has never used
- **THEN** it shows "Connect to keyconnect.example.com?" and connects only after the user confirms

#### Scenario: Second link to a used server
- **WHEN** the user signed in to `https://keyconnect.example.com` through a link, signed out, and later opens another link to the same server
- **THEN** the app goes to sign-in for keyconnect.example.com without asking "Connect to keyconnect.example.com?"

#### Scenario: Plain HTTP link
- **WHEN** the app receives `keyconnect://open?server=http://keyconnect.example.com`
- **THEN** it refuses the link and does not contact that address

#### Scenario: Link while signed out with a remembered account
- **WHEN** no account is active and the app receives a link to a server where "Ben Miller" is remembered with a valid sign-in
- **THEN** the app switches to that account without a prompt; with several accounts there it lists them instead

#### Scenario: The website is open for somebody else
- **WHEN** Ben clicks "Open in app" on the website while the app is open for Nora on the same server and Ben has an account in the app
- **THEN** the app shows "You're signed in as Nora Park here", "The website is open for Ben Miller.", "Stay as Nora" and "Switch to Ben"

#### Scenario: Somebody without an account in the app
- **WHEN** the link's person has no account in the app
- **THEN** the app says "The website is open for someone else." and offers "Add account", which signs in on that server

### Requirement: Switching to another server
The app SHALL use one account at a time. An "Open in app" link for another server while an account is active MUST ask "Switch to <host>?" with No and Switch and no setup step list. When one account on that server is remembered, the prompt shows it (name, server as small text) and Switch switches to it ("Switch between accounts"); with several, it lists them and tapping one switches; with none, Switch starts sign-in there as in "Add account". The current account stays active until that completes. On No nothing changes. A link for the active account's server changes nothing and opens the popover.

#### Scenario: Link for a remembered account
- **WHEN** Ben is active on `kc.localhost`, an account "Ben Miller" on `keyconnect.example.com` is remembered with a valid sign-in, and the app receives `keyconnect://open?server=https://keyconnect.example.com`
- **THEN** it asks "Switch to keyconnect.example.com?" showing "Ben Miller" with "keyconnect.example.com" under the name, and after Switch shows Accounts there without a browser sign-in, and the kc.localhost sign-in is not revoked

#### Scenario: Link for a second server
- **WHEN** the app is signed in to `keyconnect.example.com` and receives `keyconnect://open?server=https://other.example.org`, with no account remembered there
- **THEN** it asks "Switch to other.example.org?" and, after Switch, sign-in starts at other.example.org while the keyconnect.example.com account stays active and stored

#### Scenario: Switch declined
- **WHEN** the user answers No to "Switch to other.example.org?"
- **THEN** the app stays on its current account and makes no request to other.example.org

#### Scenario: Link for the active server
- **WHEN** Ben is active on `kc.localhost` and receives a link to `https://kc.localhost:8443`
- **THEN** no prompt shows, nothing changes and the popover opens

### Requirement: Own sign-in with Keycloak PKCE
The app SHALL sign in as a public Keycloak client using authorization code with PKCE in the system browser, requesting `offline_access`; the app never sees the password. Its offline session is independent of the browser session. The app MUST call `/api/app/*` with the access token as a bearer token, without cookies or CSRF tokens (web-security), and refresh tokens single-flight.

#### Scenario: Browser already signed in
- **WHEN** the user confirms the server and the system browser already has a Keycloak session for it
- **THEN** the sign-in completes without asking for a password and the app is signed in as that user

#### Scenario: Bearer token on API calls
- **WHEN** the signed-in app requests `/api/app/accounts`
- **THEN** the request carries `Authorization: Bearer <access token>` and no session cookie

#### Scenario: Browser sign-out
- **WHEN** the user signs out of the web client in the browser
- **THEN** the app stays signed in and its next `/api/app/*` call succeeds

#### Scenario: Parallel calls at token expiry
- **WHEN** the access token expires and the app makes 3 server calls at once
- **THEN** the app sends exactly 1 refresh request and all 3 calls use the new access token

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

### Requirement: Token storage
The app SHALL keep one refresh token per remembered account in the OS keychain and in no file. A token MUST only ever be sent to the server and issuer of its own account: The app's screens call the API with the active account's token only; a notification action ("Only the active account is live") uses its own account's token on that account's server; a revoke uses only the revoked account's own issuer. On Linux without a secret service, the app MUST keep tokens in memory only, ask the user to sign in at each start and show a notice that sign-in cannot be remembered on this computer; remembered accounts stay listed, each showing "Sign in". Keychain access MUST NOT be able to crash or stall a sign-in: on Linux it SHALL run outside the app's async workers, and a keychain write that fails SHALL end the sign-in signed in with the token kept in memory only and the same notice.

#### Scenario: Linux without secret service
- **WHEN** the AppImage starts on a Linux desktop with no secret service
- **THEN** the app shows the notice, asks the user to sign in and writes no token to disk

#### Scenario: Two accounts in the keychain
- **WHEN** the app holds accounts "Ben Miller" on `https://kc.localhost:8443` (active) and "Ben Miller" on `https://keyconnect.example.com`
- **THEN** the keychain holds one entry per account, the screens' API calls carry only the kc.localhost token, and the keyconnect.example.com token is sent to no kc.localhost address

#### Scenario: Linux accounts without secret service
- **WHEN** the AppImage starts with two remembered accounts and no secret service
- **THEN** both accounts are listed showing "Sign in" and no token is read from or written to disk

#### Scenario: Sign-in on Ubuntu GNOME with gnome-keyring
- **WHEN** a user of the `.deb` on Ubuntu 24.04 GNOME signs in through Firefox
- **THEN** the app finishes signing in, the refresh token is stored in gnome-keyring, and `pending_revokes` holds no entry for this sign-in

#### Scenario: Keychain write fails
- **WHEN** the keychain refuses to store the token after a successful browser sign-in
- **THEN** the app leaves "Finish in your browser", is signed in, and shows "Sign-in cannot be remembered on this computer. You will sign in at each start."

#### Scenario: Keychain does not answer
- **WHEN** the Linux keyring does not answer a write after a successful browser sign-in (an unlock prompt left open, a stalled secret service)
- **THEN** within a minute the app leaves "Finish in your browser", is signed in with the token in memory only, and shows the same notice

### Requirement: Live notifications from the server
The app SHALL receive server events over SSE at `/api/app/events` with its bearer token, resume with `Last-Event-ID` after a reconnect and receive undelivered events kept up to 14 days. While SSE is down the app MUST poll `/api/app/events?since=<last id>` every 60 seconds. When the server closes the stream because the session was revoked, the app MUST show the sign-in step.

#### Scenario: Reconnect after sleep
- **WHEN** the computer wakes after 3 days asleep and the app reconnects with `Last-Event-ID: 41`
- **THEN** the app receives every event after 41 created in those 3 days

#### Scenario: SSE blocked
- **WHEN** the SSE connection fails
- **THEN** the app calls `/api/app/events?since=<last id>` every 60 seconds until SSE works again

#### Scenario: Revoked while streaming
- **WHEN** the user revokes this device in the web client while the SSE stream is open
- **THEN** within 5 minutes the server closes the stream and the app shows the sign-in step

### Requirement: Stream heartbeat and resync
The server SHALL send a heartbeat comment on `/api/app/events` every 30 seconds. After 90 seconds without any data the app MUST treat the stream as down, poll every 60 seconds and keep trying to reconnect quietly, waiting 1 second after a drop and doubling the wait for each stream that ended within 60 seconds of opening, up to 60 seconds. The app MUST log each stream drop with its reason and duration, without tokens or payloads. When the resume id is older than the kept events, the server SHALL send a `resync` event and the app MUST reload all its state.

#### Scenario: Silent stream
- **WHEN** the stream stays open but no data arrives for 90 seconds
- **THEN** the app starts polling `/api/app/events?since=<last id>` every 60 seconds and retries the stream

#### Scenario: Stream closed at once
- **WHEN** a proxy closes every stream right after it opens
- **THEN** the app retries after 1, 2, 4 … seconds, at most every 60 seconds, and the footer stays "Connected" while polls succeed

#### Scenario: Resume past retention
- **WHEN** the app reconnects with `Last-Event-ID: 41` and event 41 is older than 14 days
- **THEN** the server sends a `resync` event and the app reloads accounts, gifts, queue and asks

#### Scenario: Stream behind a correctly configured edge
- **WHEN** the app is signed in to a server whose edge passes the stream unbuffered and stays idle for 10 minutes
- **THEN** the footer reads "Connected · <host>" the whole time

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

### Requirement: Popover numbers stay current
Besides reloading on server events, the popover SHALL reload its data every 60 seconds while it is shown, and at once when it is shown again after 60 seconds or more. It MUST NOT reload while hidden, during setup, or while a sheet, an expanded account, a rename or a focused field is open (a reload redraws the view); it reloads once that ends.

#### Scenario: Usage changes while the popover is open
- **WHEN** the server's 15-minute usage poll lowers an own account to 20% left while the popover stays open
- **THEN** the row shows "20% left" within 60 seconds without any action

#### Scenario: Sheet open
- **WHEN** the Connect sheet is open for 3 minutes
- **THEN** the popover does not reload until the sheet closes

### Requirement: No accounts yet
With no own accounts and no gifts received, Accounts SHALL show "Your queue" with the group's spare tokens opened (see "Spare tokens contents in the queue") and the buttons "Ask for tokens" and "Connect". When the spare tokens list no account, it SHALL show "No accounts yet." with the same two buttons.

#### Scenario: New user
- **WHEN** Bob has no accounts and no gifts, and Ben shares "Claude1" with the group
- **THEN** Accounts shows the queue with "Group's spare tokens" listing "Claude1 · Ben" and the buttons "Ask for tokens" and "Connect"

#### Scenario: Nobody shares
- **WHEN** a new user with no accounts and no gifts is in a group where nobody shares
- **THEN** Accounts shows "No accounts yet." with "Ask for tokens" and "Connect"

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

### Requirement: Sharing slider bounds
The "Don't let others go over" slider SHALL range from the larger of 10% and the sum of active gifts on the account rounded up to 5%, to the admin's highest limit (default 80%) or the provider's highest limit when set lower (10% to the group's highest, in 5% steps). For rate-limited and unlimited accounts the app MUST show only "Let my group use it", with no slider and no gifts (quota).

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

### Requirement: Short queue text
The queue SHALL carry no explanatory line; its numbers show the order (the old "When one runs out, KeyConnect moves to the next" text stays only as the card's tooltip). Each item SHALL be titled with the account name and carry a short subtitle: "Your account", "Gift from <first name>" plus " · until <weekday>" (or " · until <month day>" a week or more away) when the gift ends, and "<N> accounts" for the spare tokens. No usage text and no em-dashes.

#### Scenario: Short queue text
- **WHEN** Ana's queue holds her "Claude" (never used yet), Ben's gift "Work" ending on Friday and the spare tokens with two accounts
- **THEN** it shows the subtitles "Your account", "Gift from Ben · until Fri" and "2 accounts"
- **AND** no "Used top to bottom." or "usage shows after your first request" text appears

### Requirement: Ended gifts leave the queue
An ended gift SHALL leave the queue by itself and the app MUST tell the user.

#### Scenario: Gift ends
- **WHEN** a gift's duration runs out
- **THEN** it is removed from the queue and the message "<name>'s gift on <account> ended. It left your queue." appears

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

### Requirement: Ask message
The optional ask message SHALL be plain text of at most 200 characters. Control characters MUST be stripped and line breaks become spaces. A longer message MUST be refused with HTTP 400 and the sheet keeps Send disabled.

#### Scenario: Message with line breaks
- **WHEN** the user sends the message "Need it\nfor a demo"
- **THEN** the owner sees "Need it for a demo"

#### Scenario: Message too long
- **WHEN** an ask with a 201-character message is posted
- **THEN** the server answers HTTP 400 and no ask is created

### Requirement: Dollar plan asks and gifts
For dollar plan accounts the ask sheet and the answer slider SHALL use dollars per rolling 7 days instead of percent, labelled "every week", up to the biggest gift percent of the owner's weekly budget; the answer slider maximum follows the same rule as for percent (Answer asks), in dollars.

#### Scenario: Dollar plan ask
- **WHEN** the user asks for tokens on an API key account with a $100 weekly budget and a biggest gift of 50%
- **THEN** the amount is offered in dollars per week from $5 to $50

#### Scenario: Dollar gift label
- **WHEN** the owner gives Ana $20 on an API key account
- **THEN** the gift reads "Ana gets $20 every week" and counts against the account's rolling 7-day spend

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

### Requirement: Slider maximums round down
A slider maximum that is not a multiple of its step SHALL be rounded down to the step: 68% becomes 65% and $47.50 becomes $45. When the rounded maximum is below 5% or $5, no gift is possible and the Yes button MUST be disabled.

#### Scenario: Percent maximum rounded
- **WHEN** the limit is 80%, gifts given total 12% and the biggest gift is 100%
- **THEN** the "Give <name>" slider maximum is 65%

#### Scenario: Dollar maximum rounded
- **WHEN** the dollar maximum computes to $47.50
- **THEN** the slider maximum is $45

### Requirement: Not enough room to give
When the room left under the account's limit is below 5%, the ask card SHALL disable the Yes button and show "Not enough room left to give". The server checks the room again when the answer is saved (share-requests).

#### Scenario: Room below 5%
- **WHEN** an account has a 60% limit and active gifts totalling 57%
- **THEN** the ask card shows "Not enough room left to give" and the Yes button is disabled

### Requirement: Connect a subscription
"Connect" SHALL open a sheet to pick a provider: a search field, then "Sign in with your plan" and "Use an API key" (A-Z; multi-field providers behind "More providers"). Browser providers: the app opens the server's authorize URL, catches the redirect on the loopback port and posts it to the server; device-code providers show the code; API-key providers show the provider's fields. `keyconnect-api` runs the flow (subscription-accounts); the app MUST NOT exchange, refresh or keep provider tokens.

#### Scenario: Connect Claude
- **WHEN** the user picks Claude
- **THEN** the browser opens the Claude sign-in and the sheet says "KeyConnect stores the login on the server, never on this computer."

#### Scenario: Search providers
- **WHEN** the user opens Connect
- **THEN** "Search providers" has focus; typing "gro" shows only Groq at once (by name or id), ArrowDown moves into the list, Enter picks, Escape clears the search and a second Escape closes the sheet
- **AND** a search with no match shows "No provider matches 'zzz'"

#### Scenario: More providers
- **WHEN** the sheet opens
- **THEN** "Use an API key" lists only providers that take one key; Bedrock, Vertex AI, Azure, SageMaker, watsonx and self-hosted endpoints appear (also in search) only after "More providers"

#### Scenario: Provider fields
- **WHEN** the user picks Amazon Bedrock
- **THEN** the sheet shows its LiteLLM fields (secrets as password inputs, JSON with a file picker, optional ones marked "(optional)") and posts them as `fields`

#### Scenario: Redirect goes to the server
- **WHEN** the provider redirects to the app's loopback port with an authorization code
- **THEN** the app posts the full redirect URL to `keyconnect-api` and no provider token is written on the computer

#### Scenario: Connected
- **WHEN** the connection completes
- **THEN** the message "Connected as '<name>' (<email>). Not shared until you choose." appears (without the parenthesis when the provider returned no email or login)

### Requirement: Sign-in outcome in the browser
The loopback listener SHALL hold the browser's redirect request open until `keyconnect-api` answered the redirect post, then answer with the real outcome: "Connected as '<name>'" with the account email, or "Not connected" with the server's message (same identity, denied, expired, refused, unreachable). The page SHALL use the KeyConnect card layout, follow the system theme and be self-contained (CSP, no script), with server text escaped. The Keycloak sign-in SHALL say "You're signed in" and "Go back to KeyConnect" only once the app is signed in, else "Not signed in" with the reason.

#### Scenario: Same identity in the browser
- **WHEN** Ben signs in to the claude.ai account already connected as "Claude1"
- **THEN** the browser page says "Not connected" and "This Claude account (ben@example.com) is already connected as 'Claude1'. …", never "You're signed in"

#### Scenario: Connected in the browser
- **WHEN** the server connected the account "Claude2"
- **THEN** the browser page says "Connected as 'Claude2'" with its email and "You can close this tab."

#### Scenario: Slow server
- **WHEN** the redirect post takes longer than 20 s
- **THEN** the page says "Finishing in KeyConnect…" and the app shows the result when it arrives

#### Scenario: Keycloak sign-in fails in the app
- **WHEN** Keycloak returns to the app and the server then answers `/api/app/me` with an error
- **THEN** the browser page says "Not signed in" with the text the app shows, never "You're signed in"

### Requirement: Sign-in outcome in the app
The connect sheet SHALL show the outcome of every provider login (browser and device code): a refused or failed login shows "Not connected" with the server's message in the sheet until the user dismisses it (Back or Close), with a "Try again" action that starts the same login again; it MUST NOT close silently. A busy loopback port and a refused API key keep the form with the error.

#### Scenario: Refused, then try again
- **WHEN** a Claude login is refused for the same identity
- **THEN** the sheet shows "Not connected" and the message with the returned email, and "Try again" starts a new login with the same name

#### Scenario: Device code refused
- **WHEN** a GitHub Copilot login returns an identity already connected
- **THEN** after polling the sheet shows "This GitHub Copilot account (<login or email>) is already connected as '<name>'." with "Try again"

### Requirement: Copy the sign-in link
While a browser login waits, the sheet SHALL offer "Open browser" (the same authorize URL again) and "Copy sign-in link" with the hint "Signed in to <site> with another account? Open this link in a private window." The loopback listener receives the redirect from any local browser, a private window included.

#### Scenario: Second account in a private window
- **WHEN** Ben copies the sign-in link and opens it in a private window signed in to another Claude account
- **THEN** the redirect reaches the app and the second account connects as "Claude 2"

### Requirement: Device code sign-in states
For device code providers the app SHALL follow the server's device code state: it MUST show "The code expired, start again" when the code expires and "Sign-in was denied" when the user refuses. A device code login counts toward the 3 pending logins (subscription-accounts).

#### Scenario: Code expired
- **WHEN** the device code reaches its `expires_in` without approval
- **THEN** the sheet shows "The code expired, start again"

### Requirement: Checks on server-provided login data
The app SHALL open an authorize URL only if it uses https and no custom scheme. The loopback listener MUST bind both 127.0.0.1 and ::1 on the provider port, and no other interface, and accept only the path and `state` from the start-login response; any other request gets HTTP 404 and is not posted to the server.

#### Scenario: Non-https authorize URL
- **WHEN** the server's start-login response gives `http://auth.example.com/authorize`
- **THEN** the app opens no browser and shows that the sign-in could not start

#### Scenario: Wrong state on loopback
- **WHEN** a request reaches the loopback port with a `state` other than the expected one
- **THEN** the listener answers HTTP 404 and nothing is posted to the server

#### Scenario: Browser resolves localhost to IPv6
- **WHEN** the provider redirects to `http://localhost:1455/auth/callback` and the browser connects to `[::1]:1455`
- **THEN** the listener receives the redirect and the app posts the full redirect URL to the server

### Requirement: Budget and name at connect
When connecting a dollar plan account the sheet SHALL ask for a weekly budget in dollars. It SHALL NOT ask for a monthly fee for any plan (subscription-accounts "Plan fee from the detected plan"). Every connect SHALL offer an optional "Name" whose placeholder is the default name ("Claude", or "Claude 2" when the user has "Claude"). A refused login SHALL show the server's message with the form ready to try again.

#### Scenario: API key account
- **WHEN** the user connects an OpenAI API key account
- **THEN** the sheet asks for a weekly budget and the account is not saved without one, and no fee field is shown

#### Scenario: No fee field
- **WHEN** Ben opens Connect and picks Claude
- **THEN** the sheet shows the Name field and no fee field

### Requirement: Second account of a provider at connect
The sheet SHALL always list every provider. When the user already has an account of a provider whose login reuses the browser session, it SHALL show "To add another <provider> account, sign out of <site> in your browser first, or use another browser profile." A login refused for the user's own identity SHALL show "This <provider> account (<email or login>) is already connected as '<name>'."

#### Scenario: Second Claude account
- **WHEN** Ben, who has "Claude", opens Connect and picks Claude
- **THEN** the Name placeholder is "Claude 2" and the sign-out hint for claude.ai is shown
- **AND** a login that returns the same identity shows "This Claude account (<email>) is already connected as 'Claude'."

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

### Requirement: Weekly budget and fee values
The weekly budget SHALL be whole dollars from $1 to $100,000; an empty, 0, negative, fractional or larger value MUST be refused. The plan fee (account settings only) SHALL be $0 to $100,000 with cents allowed, or empty for the plan's price.

#### Scenario: Budget bounds
- **WHEN** the user enters a weekly budget of $0, $1, $100,000, $100,001 and $12.50
- **THEN** only $1 and $100,000 are accepted

#### Scenario: Fee with cents
- **WHEN** the user enters a plan fee of $19.99 in the account's settings
- **THEN** the account is saved with a fee of $19.99

### Requirement: Loopback port in use
When the provider's fixed loopback port is taken by another program on 127.0.0.1 or on ::1, the app SHALL show "Port N is in use by another program" and offer device code sign-in where the provider supports it.

#### Scenario: Port busy
- **WHEN** the user picks a provider whose loopback port 1455 is already in use
- **THEN** the sheet shows "Port 1455 is in use by another program" and, if the provider supports device code, a "Use a code instead" option

#### Scenario: Busy on IPv6 only
- **WHEN** port 1455 is free on 127.0.0.1 but taken on ::1
- **THEN** the sheet shows "Port 1455 is in use by another program"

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

### Requirement: Settings without keys or admin
Settings SHALL show the account list ("Account list in Settings") with the group (with "You see and share only inside your group"), Add account and Sign out in the same card; then the device label, a link to "API key and tool setup" on the website, Open at login, Notifications, Run setup again, Theme and a link to "Usage metrics". There is no "Sign in as someone else", no "Change server" and no separate Sign out section. The app MUST NOT show API keys, set up tools, contain an admin screen or link to the LiteLLM admin site.

#### Scenario: Admin settings
- **WHEN** a user with the `keyconnect-admin` role opens Settings
- **THEN** Settings looks the same as for a member, with no role chip, no admin screen and no admin site link

#### Scenario: Sign out
- **WHEN** the user clicks Sign out
- **THEN** the app deletes the active account's offline session, forgets its token, removes the account from the list and shows the signed-out screen ("Signed-out screen")
- **AND** a browser session the app's sign-in was attached to (the browser was already signed in, e.g. to the web client) ends with it; a browser session the app's sign-in did not use stays

#### Scenario: Server shown with the account
- **WHEN** Ben Miller, signed in to `https://kc.localhost:8443` and with no other account, opens Settings
- **THEN** the card shows "Ben Miller" checked with "kc.localhost" as small text under the name, then Add account and Sign out, and no other account control

### Requirement: Sign out while offline
When the account's server cannot be reached, Sign out SHALL remove the account from the list at once and show the signed-out screen ("Signed-out screen"). The app MUST keep the revoke pending (its token only in the OS keychain) and retry it, also after a restart where "Token storage" allows a keychain (without one, only while the app runs), and on success end the device on the website and the offline session. After 30 days it deletes the token; the device then stays revocable on the website.

#### Scenario: Offline sign-out
- **WHEN** the user clicks Sign out with the server unreachable and the server comes back 10 minutes later
- **THEN** the signed-out screen shows at once, the account is gone from the list, and after the server returns the offline session is revoked

#### Scenario: Quit before the revoke
- **WHEN** the user signs out offline, quits the app, and starts it again after the server is back
- **THEN** the pending revoke runs at that start, the device is gone from the website's device list, and no token for that account remains on the computer

### Requirement: App self-update
The app SHALL update itself with the Tauri updater from the server it is connected to on macOS, Windows and AppImage, using the update manifest URL of that server set at runtime and installing only an update file (macOS `.app.tar.gz`, Windows NSIS Setup.exe, AppImage) whose Tauri `.sig` signature verifies against the public key built into the app (release-deployment). Installs from .deb MUST NOT self-update and SHALL show "Update available, download from the Desktop app page".

#### Scenario: AppImage update
- **WHEN** the server offers 0.9.1 with a valid signature and the AppImage at 0.9.0 checks for updates
- **THEN** the app downloads and installs 0.9.1

#### Scenario: Installed from .deb
- **WHEN** the server offers 0.9.1 and the app was installed from a .deb at 0.9.0
- **THEN** the app shows "Update available, download from the Desktop app page" and installs nothing

### Requirement: No downgrade through the updater
The app SHALL refuse an update whose version is lower than the installed version, even when its update file signature verifies.

#### Scenario: Server rolled back
- **WHEN** the installed app is 0.9.1 and the server's manifest offers 0.9.0
- **THEN** the app installs nothing and stays on 0.9.1

### Requirement: Server API compatibility
The app SHALL send `X-KeyConnect-App: <version>` on every `/api/app/*` call and read the API version and `minAppVersion` from `/api/public/config`. On a matching API major it MUST keep working with the listed features; on a different major it SHALL show "Your server and app versions don't match". An app older than `minAppVersion`, or answered HTTP 426, MUST show that it must update and make no `/api/app/*` call; the updater still checks for updates.

#### Scenario: Same major
- **WHEN** the app speaks API 1.3 and the server's config reports API 1.2
- **THEN** the app works normally and uses only the features in the server's config

#### Scenario: Major differs
- **WHEN** the app speaks API 2.0 and the server's config reports API 1.4
- **THEN** the app shows "Your server and app versions don't match"

#### Scenario: App older than minimum
- **WHEN** the app is 0.9.0 and the server's config reports `minAppVersion` 0.10.0
- **THEN** the app shows that it must update and makes no `/api/app/*` call
- **AND** the updater fetches the update manifest and installs a newer update file

#### Scenario: Version header
- **WHEN** the app at 0.9.0 requests `/api/app/accounts`
- **THEN** the request carries `X-KeyConnect-App: 0.9.0`

### Requirement: Themes follow the system
The app SHALL default to the System theme: light or dark from the OS, and high contrast when the OS asks for more contrast, following live OS changes. Settings SHALL offer System, Light, Dark and High contrast, remembered on the device. Every screen MUST pass WCAG 2.2 AA in all three themes and use no em dashes in visible text.

#### Scenario: System dark
- **WHEN** the preference is System and the OS is in dark mode without more contrast
- **THEN** the dark theme is applied

#### Scenario: Pick high contrast
- **WHEN** the user selects High contrast in Settings
- **THEN** the high contrast theme applies and stays after the app restarts

### Requirement: Desktop verification split
CI SHALL build the app for every platform, sign it where the signing secrets exist (release-deployment "Signed installers"), run a startup smoke test and the package checks of each build, and test the bundled web view in a browser. Tray, popover and system notification behaviour SHALL be verified with a manual checklist on macOS, Windows and Linux before each release.

#### Scenario: Release checklist
- **WHEN** a release candidate is built
- **THEN** CI reports build, signing status, startup smoke and package check results per platform and the release is blocked until the per-OS tray and notification checklist is signed off

#### Scenario: Package checks
- **WHEN** CI has built the installers of a release candidate
- **THEN** each macOS app passes `codesign --verify --deep --strict`, declares a minimum macOS no higher than 11 and starts from its DMG; the AppImage and .deb start on Ubuntu 22.04; the Windows Setup.exe installs silently with the KeyConnect name and version, starts, uninstalls cleanly and upgrades an install of the previous release

### Requirement: Screens not drawn in the mockup
Screens the specs define but the app mockup does not draw SHALL follow the spec text and reuse the mockup's components and tokens (D13 exceptions): the port-busy message, the .deb update message, the version mismatch message, the weekly budget and name fields, the plan fee field, "Usage unknown, shared use paused", the ask-limit messages, "Paused by an admin", the device label field, the "Switch to <host>?" prompt listing several accounts or none, the "Your account" row and the keychain notice on the signed-out screen. Mockup data rows no spec defines are illustrative only.

#### Scenario: Version mismatch screen
- **WHEN** the app shows "Your server and app versions don't match"
- **THEN** the message uses an existing mockup component and theme tokens and no new component is introduced

#### Scenario: Budget field at connect
- **WHEN** the user connects an API key account
- **THEN** the weekly budget and name fields use the mockup's existing form field component

#### Scenario: Switch prompt with several accounts
- **WHEN** the "Switch to <host>?" prompt lists two accounts
- **THEN** it uses the account rows of the approved Settings card and no new component

### Requirement: Signed-in app resumes at start
After a successful sign-in the app SHALL remember the account's server, Keycloak issuer and desktop client id with the account, whichever way the server was chosen (typed address or "Open in app" link). At the next start an app with an active account, its stored session and these remembered values MUST resume that session without asking to sign in, also when the server cannot be reached. This does not apply where "Token storage" keeps tokens in memory only.

#### Scenario: Start after Open in app setup
- **WHEN** a user finished setup through "Open in app" for `https://keyconnect.example.com`, quits the app and starts it again
- **THEN** the app is signed in without a sign-in step and the popover shows Accounts when opened

#### Scenario: Start after typed address setup
- **WHEN** a user finished setup by typing `keyconnect.example.com`, quits and starts the app again
- **THEN** the app is signed in without a sign-in step and the popover shows Accounts when opened

#### Scenario: Server unreachable at start
- **WHEN** the app starts with a stored session and remembered values, and the server cannot be reached
- **THEN** it shows no setup or sign-in step; the footer shows the connection state and the app reconnects when the server returns

#### Scenario: Setup not finished before quitting
- **WHEN** a user of an older version signed in, quit before Done on the Background step, and starts this version
- **THEN** the app is signed in and shows Accounts, without a setup step

### Requirement: When the app asks to sign in again
At start, or later for any remembered account, the app SHALL ask to sign in again only when no session is stored for that account or Keycloak refuses the session's refresh with `invalid_grant` (the session was signed out, revoked on the website, ended by an admin, or expired). A server 401, any other Keycloak error, a network error, a timeout, a 5xx, a keychain that cannot be read, a version mismatch or a must-update answer MUST NOT forget the stored session. A refusal during a switch follows "A failed switch keeps the current account". When it asks, it keeps the account in the list showing "Sign in", keeps its server, issuer and client id, and shows the "Signed-out screen", where that account comes first as the most recently used.

#### Scenario: Session ended at the server
- **WHEN** the app starts and Keycloak refuses the stored session's refresh with `invalid_grant`
- **THEN** the app forgets the stored token and shows "Sign in to KeyConnect" with that account first, showing "Sign in"

#### Scenario: Keychain cannot be read
- **WHEN** the app starts and the OS keychain refuses to return the stored session
- **THEN** it shows "Sign in to KeyConnect" with that account first and the notice "Sign-in could not be read from the keychain yet. KeyConnect keeps trying; unlock the keychain or sign in."
- **AND** it keeps retrying in the background and resumes the session without a sign-in once the keychain answers

#### Scenario: Other Keycloak error
- **WHEN** a refresh gets HTTP 400 `invalid_client` or HTTP 401 with a page that is not JSON
- **THEN** the stored session is kept, the footer shows "Reconnecting… · <host>" and the refresh is retried

### Requirement: Remembered sign-in values are checked at start
At start and at each switch the app SHALL use an account's remembered issuer only if it passes the same checks as at sign-in (same origin as that account's server, `https`, path under `/auth/`). An account with no valid remembered issuer or client id SHALL take them from its server's public config, with the same checks, remember them on that account only and resume its stored session. When that config cannot be read, the app SHALL keep the stored token, show the sign-in for that account and retry in the background, 5 seconds doubling to 5 minutes, resuming the session without a sign-in once the config is read; version outcomes follow "Server API compatibility".

#### Scenario: Install from before the fix
- **WHEN** the app starts with a server remembered but no issuer or client id, a valid session in the keychain, and the server reachable
- **THEN** it takes the issuer and client id from the server's public config, remembers them, and is signed in without a sign-in step, with one config read at that start

#### Scenario: Server down during the repair
- **WHEN** the same app starts while the server cannot be reached
- **THEN** it shows the sign-in step for that server, keeps the stored token, and when the server answers it is signed in without a sign-in step, without a restart

#### Scenario: Remembered issuer on another host
- **WHEN** the settings hold the issuer `https://login.other.example/auth/realms/keyconnect` for an account on `https://keyconnect.example.com`
- **THEN** the app does not send the stored token to that issuer; it reads the server's public config and uses its issuer if that passes the checks

#### Scenario: Incompatible server during the repair
- **WHEN** an app from before the fix starts and the server's API major does not match the app's
- **THEN** it shows "Your server and app versions don't match" and keeps the stored token

### Requirement: A new sign-in replaces the stored session
When the app signs in as an account it already holds (same server, same user id from `/api/app/me`), it SHALL keep the new session on that account and revoke the previous one at the server (best effort, retried as in "Sign out while offline"), so repeated sign-ins do not leave offline sessions behind. A sign-in as another person on the same server adds an account and revokes nothing. A sign-in counts only once `/api/app/me` answers for the new session; otherwise the app revokes the new session and shows the error, or the must-update message for 426 ("Server API compatibility"). Sign-ins from Add account and from a row showing "Sign in" use a fresh login, so the sign-in page asks which person. A sign-in started from a row whose person is not yet known fills that row; there are never two rows for one person on one server. This applies to every sign-in path: Add account, a row showing "Sign in", "Open in app" and the setup wizard, which never removes accounts.

#### Scenario: Sign in again
- **WHEN** a session for Ben on `https://keyconnect.example.com` is stored and Ben signs in to the same server again
- **THEN** the new session is stored and the previous offline session is revoked at the server

#### Scenario: Another person on the same server
- **WHEN** Ben is signed in on `https://kc.localhost:8443` and Priya Raman signs in there through Add account
- **THEN** the list holds both accounts, Priya's is active, and Ben's offline session is not revoked

### Requirement: Start at login stays in the menu bar
When the app starts at login ("Open at login"), it SHALL stay in the menu bar (system tray) and MUST NOT open the popover by itself, also when sign-in is needed; the tray icon's tooltip then reads "KeyConnect: sign in needed" and a click on the icon opens the sign-in step. A start by the user (opening the app, also while it runs) SHALL open the popover, signed in or not. The restart after an update opens nothing.

#### Scenario: Login start without a session
- **WHEN** the computer starts, the app opens at login, and no session is stored for its server
- **THEN** no popover opens; the tooltip reads "KeyConnect: sign in needed" and clicking the icon shows the sign-in step

#### Scenario: Login start with a session
- **WHEN** the app opens at login with a stored session
- **THEN** no popover opens and the app is signed in

#### Scenario: User opens the app before finishing setup
- **WHEN** the user opens KeyConnect from Applications (or the Start menu) and setup is not finished
- **THEN** the popover opens at the tray icon on the setup step

#### Scenario: User opens the app while signed in
- **WHEN** a signed-in user opens KeyConnect from Applications, the Start menu or a file
- **THEN** the popover opens on Accounts

### Requirement: Popover opened by the app appears at the tray icon
Whenever the app opens the popover by itself (a start by the user, an "Open in app" link, a session ended at the server), it SHALL appear where a click on the icon opens it ("Popover look per platform"). It MUST wait until the menu-bar or tray icon is placed on the screen (up to 5 seconds); on macOS, if the icon is still not placed, it MUST NOT open the popover anywhere else.

#### Scenario: Opened right after start
- **WHEN** the app opens the popover within a second of starting, before macOS has placed the menu-bar icon
- **THEN** the popover appears under the menu-bar icon with its arrow pointing at it, never at the bottom-left of the screen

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

### Requirement: KeyConnect on this computer
On the first-run Server step, with no server stored and no "Open in app" link pending, the app SHALL check the one fixed address `https://kc.localhost:8443` and show "KeyConnect on this computer" ("kc.localhost · certificate trusted") with "Use it" only when that address answers `/api/public/config` within 2 seconds over TLS with a certificate the operating system trusts, and the config passes "Server discovery before sign-in". The check MUST send no token or cookie, MUST NOT try other addresses or ports, and MUST NOT connect or sign in. "Use it" SHALL only fill the address field, which stays editable; Continue proceeds as for a typed address. This SHALL behave the same on macOS, Windows and Linux.

#### Scenario: Local server with a trusted certificate
- **WHEN** a local staging stack runs at `https://kc.localhost:8443` with its CA trusted by the OS and the user opens the Server step for the first time
- **THEN** "KeyConnect on this computer" with "Use it" is shown, and the address field is empty

#### Scenario: Use it fills, does not connect
- **WHEN** the user clicks "Use it"
- **THEN** the field holds `https://kc.localhost:8443`, no sign-in starts, and the user can clear or overwrite it before Continue

#### Scenario: Certificate not trusted
- **WHEN** the local server's certificate is not trusted by the OS
- **THEN** no suggestion is shown

#### Scenario: Something else on the port
- **WHEN** a program that is not KeyConnect, or whose config names an issuer on another host, answers on `https://kc.localhost:8443`
- **THEN** no suggestion is shown

#### Scenario: Nothing running
- **WHEN** nothing answers at `https://kc.localhost:8443` within 2 seconds
- **THEN** no suggestion is shown and the Server step works as before

### Requirement: Account list in Settings
Each remembered account (a person on a KeyConnect server) SHALL be one row: the person's name, or "Your account" while the name is not yet known, with the server's host as small text under it. Rows are ordered by last use, so the active account is first and checked. An account whose sign-in ended MUST show "Sign in" with an icon. Tapping a row other than the active one MUST switch to it ("Switch between accounts").

#### Scenario: Three accounts
- **WHEN** Ben holds "Ben Miller" on kc.localhost (active), "Ben Miller" on keyconnect.example.com, and "Priya Raman" on kc.localhost whose sign-in ended
- **THEN** Settings lists the three rows with their hosts under the names, the first checked and Priya's row showing "Sign in"

#### Scenario: Pick an ended account
- **WHEN** Ben taps Priya Raman's row showing "Sign in"
- **THEN** the browser sign-in for kc.localhost starts and the app shows "Finish in your browser"; Ben's account stays active until it completes

### Requirement: Switch between accounts
Switching SHALL resume the chosen account's stored session without a browser sign-in and only then make it active, also when its server is unreachable but its remembered values are valid (as at start); the previous account MUST stay stored and not be revoked. While the switch runs the current account stays active. No start or switch uses one account's issuer or token with another account's server.

#### Scenario: Back to the first account
- **WHEN** Ben switched from kc.localhost to keyconnect.example.com and switches back within the kc.localhost session lifetime
- **THEN** the app shows Accounts for kc.localhost without a browser sign-in

#### Scenario: Switch to an unreachable server
- **WHEN** Ben switches to a remembered account whose server cannot be reached and whose remembered values are valid
- **THEN** that account becomes active and the footer shows it reconnecting, without a sign-in step

#### Scenario: Quit during a sign-in on a new server
- **WHEN** the app is active on `https://a.example.com`, starts sign-in at `https://b.example.com` that has no remembered account, and quits before it completes
- **THEN** at the next start it resumes the `https://a.example.com` account, holds nothing for `https://b.example.com`, and has sent no `https://a.example.com` token to any `https://b.example.com` address

### Requirement: A failed switch keeps the current account
When a switch fails, the current account SHALL stay active. When the server refuses the chosen session, the app forgets that token, the row shows "Sign in" and the browser sign-in for that account starts. When the chosen server is incompatible ("Server API compatibility"), the app shows that server's message.

#### Scenario: Refused session
- **WHEN** Ben switches to "Ben Miller" on keyconnect.example.com and that server refuses the stored session
- **THEN** the row shows "Sign in", the browser sign-in for keyconnect.example.com starts, and kc.localhost stays active until it completes

#### Scenario: Incompatible server
- **WHEN** Ben switches to an account whose server reports another API major
- **THEN** the app stays on his current account and shows "Your server and app versions don't match" for that server

### Requirement: Remove an account that cannot sign in
"Finish in your browser" for an account showing "Sign in" SHALL offer "Remove account" next to Cancel. It cancels the sign-in and removes the account and its values from the computer at once; such an account holds no token, so there is nothing to revoke.

#### Scenario: Server gone
- **WHEN** Ben taps "Priya Raman" showing "Sign in" on a server that no longer answers, then "Remove account"
- **THEN** Priya's row is gone, nothing for that account remains on the computer, and Ben's account stays active

### Requirement: Add account
Add account SHALL open a screen "Add account" with the active server's host (when signed out: the last used server's) as small text, "Other server", Back and Sign in. Sign in MUST start the browser sign-in on that server with a fresh login, so the sign-in page asks which person. The current account stays active until the new sign-in is stored; Back, Cancel or a failed sign-in keep it.

#### Scenario: Add a person on the same server
- **WHEN** Ben, on kc.localhost, clicks Add account and Sign in, and Priya Raman signs in on the sign-in page
- **THEN** Priya's account is added and active, Ben's stays in the list and keeps its offline session, and local settings are unchanged

#### Scenario: Browser still signed in as Ben
- **WHEN** the browser has a Keycloak session for Ben and Ben clicks Add account and Sign in
- **THEN** the sign-in page asks for an account instead of signing Ben in again

#### Scenario: Cancelled
- **WHEN** Ben clicks Add account, Sign in, and then Cancel in "Finish in your browser"
- **THEN** Ben's account stays active and nothing is added

### Requirement: Other server
"Other server" on "Add account" or the "Signed-out screen" SHALL reveal a Server field, hidden until then, prefilled with that server and with a clear button. A typed address follows "Typed server address rules" and "Server discovery before sign-in", and Sign in is disabled while the field is empty.

#### Scenario: Add an account on another server
- **WHEN** Ben clicks Add account, Other server, types `keyconnect.example.com` and clicks Sign in
- **THEN** the app reads `https://keyconnect.example.com/api/public/config`, starts sign-in there, and kc.localhost stays signed in

#### Scenario: One server only
- **WHEN** Ben opens Add account
- **THEN** no server field is shown until he clicks "Other server"

#### Scenario: Empty field
- **WHEN** Ben clicks "Other server" and clears the field
- **THEN** Sign in is disabled

### Requirement: Only the active account is live
The app SHALL hold the event stream, polling, footer state and system notifications (including login expiry) for the active account only; an event arriving for any other account only advances that account's own cursor. A notification already shown acts with its own account's token on its own server. Switching back MUST resume from that account's cursor, following "Stream heartbeat and resync" when it is older than the kept events.

#### Scenario: Ask to an inactive account
- **WHEN** someone on keyconnect.example.com asks Ben for tokens while his kc.localhost account is active
- **THEN** no notification shows; after Ben switches to keyconnect.example.com the ask appears in Asks

#### Scenario: Back after more than 14 days
- **WHEN** Ben switches back to an account whose kept event cursor is older than 14 days
- **THEN** the server sends `resync` and the app reloads accounts, gifts, queue and asks for that account

#### Scenario: Answer an older notification
- **WHEN** Ben switched to keyconnect.example.com and then clicks "Yes, give" on a notification from his kc.localhost account
- **THEN** the answer is sent to kc.localhost with the kc.localhost token, and keyconnect.example.com stays active

#### Scenario: Event during a switch
- **WHEN** an event from kc.localhost arrives while Ben switches to keyconnect.example.com
- **THEN** only the kc.localhost cursor advances, and no notification or footer change shows for it

### Requirement: Update keeps the signed-in account
At the first start of a version with accounts, the app SHALL turn its stored server, issuer, client id, event cursor and stored session into one active account before anything else, also offline, without a sign-in and without revoking the session. With no stored session no account is created; an unreadable keychain or an interrupted conversion MUST make the conversion run again at the next start.

#### Scenario: Update while signed in
- **WHEN** an app signed in to `https://kc.localhost:8443` as Ben updates to this version and starts
- **THEN** it is signed in as Ben without a sign-in step, its events continue from the stored cursor, and Settings lists one account

#### Scenario: Update while offline
- **WHEN** the same app starts after the update with the server unreachable
- **THEN** Settings lists one account and the app reconnects when the server returns, without a sign-in step

#### Scenario: Keychain locked at the first start
- **WHEN** the updated app starts and the OS keychain cannot be read
- **THEN** no account is created, the stored values stay, and the conversion runs at the next start with a readable keychain

#### Scenario: Update while signed out
- **WHEN** an app with a stored server but no stored session updates and starts
- **THEN** it shows "Sign in to KeyConnect" with that server's host as small text and no account in the list

### Requirement: Signed-out screen
When the app needs a sign-in and setup was finished on this computer, it SHALL show "Sign in to KeyConnect" without setup steps. With remembered accounts it lists them as in "Account list in Settings", without a check, plus Add account; tapping one switches to it. With none it shows the last used server's host as small text, Sign in and "Other server" (as in "Add account"). After a sign-in the app goes to Accounts; theme, device label and Open at login are kept.

#### Scenario: Signed out with other accounts
- **WHEN** Ben signs out of kc.localhost while "Ben Miller" on keyconnect.example.com is remembered
- **THEN** the screen lists "Ben Miller" with "keyconnect.example.com" under the name and Add account

#### Scenario: Signed out with no other account
- **WHEN** Ben signs out of his only account on `https://kc.localhost:8443`
- **THEN** the screen shows "Sign in to KeyConnect", "kc.localhost" as small text, Sign in and "Other server", and no server field

### Requirement: keyconnect links on Linux
The Linux desktop entry SHALL pass the opened link to the app (`Exec=keyconnect-desktop %u` with `MimeType=x-scheme-handler/keyconnect`), so a `keyconnect://` link reaches the app as on macOS and Windows.

#### Scenario: Open in app link on Ubuntu
- **WHEN** a user on Ubuntu clicks "Open in app" (`keyconnect://open?server=https://kc.example.com`) in the browser
- **THEN** KeyConnect starts or comes to the front and asks "Connect to kc.example.com?"

### Requirement: Sessions are kept alive in the background
The app SHALL refresh the stored session of every remembered account that does not show "Sign in" at start and whenever 12 hours have passed since its last refresh, checking hourly, so a running app never reaches the offline idle timeout (web-security). It SHALL check access-token expiry against both the monotonic and the wall clock. `invalid_grant` marks that account "Sign in"; any other failure waits for the next check.

#### Scenario: App running for weeks
- **WHEN** the app runs for 40 days with two remembered accounts and nobody opens the popover
- **THEN** each account's session is refreshed at least once a day and both stay signed in

#### Scenario: Laptop wakes after a night
- **WHEN** the computer slept for 8 hours with a cached access token that had 4 minutes left
- **THEN** the first call after waking refreshes the token first and succeeds, and the app stays signed in

### Requirement: A server refusal is not a sign-out
When the server answers an `/api/app/*` call or the event stream with 401, the app SHALL drop its cached access token, refresh once (single-flight) and repeat the request once. Only Keycloak's `invalid_grant` on that refresh signs the account out. A second 401 after a successful refresh SHALL be treated as a transient failure: the stored session is kept, the footer shows "Reconnecting… · <host>" and the app retries with backoff. The app MUST NOT revoke a session it did not sign out of.

#### Scenario: Expired token after sleep
- **WHEN** the server answers 401 because the access token expired, and the refresh succeeds
- **THEN** the request is repeated with the new token and succeeds, and no sign-in is shown

#### Scenario: Device revoked on the website
- **WHEN** the user revokes the app's device on the website and the server then answers 401
- **THEN** the refresh gets `invalid_grant` and the app shows the signed-out screen

#### Scenario: Server keeps refusing a live session
- **WHEN** the server answers 401 twice although the refresh succeeded
- **THEN** the app keeps the session, the footer shows "Reconnecting… · <host>", and no revoke is sent to Keycloak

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

### Requirement: Links reach the AppImage
On Linux nothing installs the AppImage, so the app SHALL register itself as the `keyconnect://` handler when it starts as
an AppImage and the `.deb`'s entry is not installed. The user's desktop entry MUST start the AppImage file with the link
(`%u`) and carry a name and the icon; after the file moved, the next start MUST point the entry to the new path. A link
SHALL reach the running app. Missing xdg tools MUST NOT stop the start.

#### Scenario: Link to the running AppImage
- **WHEN** the AppImage is running and the desktop opens `keyconnect://open?server=https://keyconnect.example.com`
- **THEN** the running app receives the link and no second app keeps running

#### Scenario: Moved AppImage
- **WHEN** the person moves the AppImage to another folder and starts it
- **THEN** `keyconnect://` links open the file at its new place

#### Scenario: .deb installed
- **WHEN** the `.deb` is installed and an AppImage starts
- **THEN** the AppImage registers nothing

#### Scenario: No xdg tools
- **WHEN** the AppImage starts on a system without the xdg tools
- **THEN** the app starts and reports that links are not registered

### Requirement: What was typed stays
In the Connect sheet every typed value SHALL survive an error and a redraw until the sheet closes. An example value SHALL be a hint next to
the field, never look like a filled-in value.

#### Scenario: Budget missing
- **WHEN** a user pastes an API key, leaves the weekly budget empty and clicks Connect
- **THEN** the sheet asks for the budget, and the key and the name are still there

### Requirement: One notice per matter
The app SHALL show a notice once: a repeated one is not added again, and the notices about the keychain replace each other in place. A
sign-in that is remembered SHALL remove the keychain notice.

#### Scenario: Keychain stays locked
- **WHEN** the keychain cannot be read several times in a row
- **THEN** the app shows one keychain notice

### Requirement: The panel recovers from a lost web process
When the process that draws the panel ends, the app SHALL load the panel again by itself, at most 3 times within a minute, and write a log
line each time. When the panel is opened and its page does not answer within 5 seconds, the app SHALL load it again.

#### Scenario: The web process is killed
- **WHEN** the panel's web process ends while the app runs
- **THEN** the panel shows its page again without a restart of the app, and the log names the reason

#### Scenario: It ends again and again
- **WHEN** the web process ends a fourth time within a minute
- **THEN** the app does not load the panel by itself; starting the app again or opening the panel does

### Requirement: The account returns when the keychain opens
An account that could not resume because the keychain was locked SHALL reconnect by itself after the keychain opens, also while a sign-in
waits in the browser: the app shows Accounts without Cancel and without a restart.

#### Scenario: Unlocked during a sign-in
- **WHEN** a user clicks the remembered account while the keychain is locked, then unlocks the keychain
- **THEN** the app leaves "Finish in your browser" and shows the account as connected

### Requirement: Enter continues from a server address
In every server address field Enter SHALL do what the screen's main button does. After an address that cannot be used the field SHALL keep the
focus.

#### Scenario: Typed address
- **WHEN** a user types `keyconnect.example.com` in the setup's server address field and presses Enter
- **THEN** the app checks the server and shows the Sign in step
