# Spec Delta

## MODIFIED Requirements

### Requirement: Setup wizard
On first run the app SHALL show a setup wizard with four steps: Server, Sign in, Notifications, Background. The server step accepts the server address from the website's "Open in app" link or a typed server address. Once the wizard was finished on this computer (Done on the Background step), the app MUST NOT show the Notifications and Background steps again, also after Sign out or a new sign-in; they stay in Settings. "Run setup again" in Settings MUST restart the wizard at step 1 with the stored server address filled in.

#### Scenario: Sign in step
- **WHEN** the user clicks Sign in on step 2
- **THEN** the company sign-in opens in the browser and the app shows "Finish in your browser" with a Cancel button

#### Scenario: Finish setup
- **WHEN** the user clicks Done on the Background step
- **THEN** the popover opens on Accounts and the message "Setup done. KeyConnect is in the menu bar." appears

#### Scenario: Run setup again
- **WHEN** a user signed in to `https://keyconnect.example.com` clicks "Run setup again"
- **THEN** the wizard opens on the Server step with `https://keyconnect.example.com` in the address field

### Requirement: Settings without keys or admin
Settings SHALL show the user's name, email and server (the server's host under the name), "Sign in as someone else", the group (with "You see and share only inside your group"), the device label, a link to "API key and tool setup" on the website, Open at login, Notifications, Run setup again, Theme, a link to "Usage metrics", and Sign out as its own row reading "Signs <first name> out of KeyConnect on this computer", with no server address next to it. The app MUST NOT show API keys, set up tools, contain an admin screen or link to the LiteLLM admin site.

#### Scenario: Admin settings
- **WHEN** a user with the `keyconnect-admin` role opens Settings
- **THEN** Settings looks the same as for a member, with no role chip, no admin screen and no admin site link

#### Scenario: Sign out
- **WHEN** the user clicks Sign out
- **THEN** the app deletes its offline session, forgets its tokens and shows "Sign in to KeyConnect" for the same server ("Sign in again keeps the server")
- **AND** a browser session the app's sign-in was attached to (the browser was already signed in, e.g. to the web client) ends with it, as Keycloak 26.1+ keeps the two in one session; a browser session the app's sign-in did not use stays

#### Scenario: Server shown with the account
- **WHEN** Ben Miller, signed in to `https://kc.localhost:8443`, opens Settings
- **THEN** "Server kc.localhost" is shown under his name and email, and the Sign out row reads "Signs Ben out of KeyConnect on this computer"

### Requirement: When the app asks to sign in again
At start or later the app SHALL ask to sign in again only when no session is stored, the stored session cannot be read from the keychain, the server refuses the session's refresh, or the server ends the session (signed out elsewhere or revoked). In each case it shows "Sign in to KeyConnect" for the same server ("Sign in again keeps the server") and keeps the server, issuer and client id.

#### Scenario: Session ended at the server
- **WHEN** the app starts and the server refuses the stored session's refresh
- **THEN** the app forgets the stored token and shows "Sign in to KeyConnect" for the same server

#### Scenario: Keychain cannot be read
- **WHEN** the app starts and the OS keychain refuses to return the stored session
- **THEN** it shows "Sign in to KeyConnect" for the same server and a notice that sign-in could not be read from the keychain

## ADDED Requirements

### Requirement: Sign in again keeps the server
When the app needs a sign-in, a server is stored and the setup wizard was finished on this computer before, it SHALL show one screen "Sign in to KeyConnect" with the stored server's host ("Your server"), a Sign in button and a "Change server" link, with no address field and no setup steps. After the sign-in completes, the app MUST go to Accounts. Theme, device label, Open at login and the server SHALL be kept. A first run that has not reached Done keeps the wizard ("Setup wizard", "Signed-in app resumes at start").

#### Scenario: Sign in after Sign out
- **WHEN** Ben signed out of `https://kc.localhost:8443` and opens the app
- **THEN** it shows "Sign in to KeyConnect" with "kc.localhost", Sign in and "Change server", and no Server, Notifications or Background step

#### Scenario: Back on Accounts after signing in
- **WHEN** Ben, who finished setup before, signs in on that screen
- **THEN** the popover shows Accounts and no wizard step is shown

#### Scenario: First run not finished
- **WHEN** a user typed a server on the first run, quit before signing in, and starts the app again
- **THEN** the wizard shows its Sign in step, not "Sign in to KeyConnect"

### Requirement: Change server only on purpose
The server SHALL be changed only through "Change server" on the sign-in screen or "Run setup again". "Change server" MUST open a screen "Change server" with the address field filled with the stored server, a clear button, the hint "Your account belongs to this server. On another server you sign in with that server's account; your accounts and gifts here don't move.", Back and Continue. Continue MUST stay disabled while the normalized address equals the stored server. Back MUST keep the stored server. A new address follows "Typed server address rules", "Server discovery before sign-in" and "Changing the server clears its sign-in values".

#### Scenario: Prefilled and unchanged
- **WHEN** Ben opens "Change server" while `https://kc.localhost:8443` is stored
- **THEN** the field holds `https://kc.localhost:8443` and Continue is disabled

#### Scenario: Back keeps the server
- **WHEN** Ben clears the field, types `other.example.org` and clicks Back
- **THEN** the sign-in screen shows "kc.localhost" and nothing is sent to other.example.org

#### Scenario: Another server
- **WHEN** Ben types `other.example.org` and clicks Continue
- **THEN** the app forgets kc.localhost's issuer and client id, reads `https://other.example.org/api/public/config` and shows the sign-in screen for other.example.org

### Requirement: Sign in as someone else
Settings SHALL offer "Sign in as someone else" ("Same server, this app's settings kept"). It MUST start the browser sign-in for the stored server with a fresh login, so the sign-in page asks for an account even when the browser is signed in, and show "Finish in your browser" over Settings with Cancel. The current session MUST stay in use until the new sign-in is stored; Cancel or a failed sign-in keep it. After the new sign-in, the previous session is revoked ("A new sign-in replaces the stored session"), the app shows Accounts with "Signed in as <name>", and no setup step is shown. Local settings are kept.

#### Scenario: Another person on the same computer
- **WHEN** Ben, signed in, clicks "Sign in as someone else" and Priya Raman signs in on the sign-in page
- **THEN** the app shows Accounts with "Signed in as Priya Raman", Ben's offline session is revoked, and the theme and Open at login are unchanged

#### Scenario: Browser still signed in as Ben
- **WHEN** the browser has a Keycloak session for Ben and Ben clicks "Sign in as someone else"
- **THEN** the sign-in page asks for an account instead of signing Ben in at once

#### Scenario: Cancelled
- **WHEN** Ben clicks Cancel while "Finish in your browser" is shown
- **THEN** Ben stays signed in and nothing changes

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
