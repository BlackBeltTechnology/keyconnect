# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
