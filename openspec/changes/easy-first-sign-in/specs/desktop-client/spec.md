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
- **WHEN** the first screen shows kc.example.com and the user clicks "Use another server"
- **THEN** the app asks for the server address, and Back returns to kc.example.com

#### Scenario: Nothing before the click
- **WHEN** the app starts for the first time and finds an address in an installer's name
- **THEN** it opens no browser and makes no request to that address until the user clicks Sign in

### Requirement: Setup wizard
On first run without an address from the installer's name the app SHALL show a setup wizard with two steps: Server, Sign in. The server step accepts the server address from the website's "Open in app" link or a typed server address; Connect on "Connect to <host>?" MUST start the sign-in without another click. A completed sign-in SHALL finish setup: the app opens on Accounts and asks nothing more. Notifications and Open at login keep their defaults and MUST stay reachable in Settings. "Run setup again" in Settings MUST restart the wizard at step 1 with the stored server address filled in.

#### Scenario: Sign in step
- **WHEN** the user clicks Sign in on step 2
- **THEN** the company sign-in opens in the browser and the app shows "Finish in your browser" with a Cancel button

#### Scenario: Finish setup
- **WHEN** the first sign-in on this computer is complete
- **THEN** the popover opens on Accounts with "Connected" in the footer and the message "Setup done. KeyConnect is in the menu bar." appears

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
