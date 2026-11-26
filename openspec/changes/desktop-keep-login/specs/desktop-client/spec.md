# Spec Delta

## ADDED Requirements

### Requirement: Signed-in app resumes at start
After a successful sign-in the app SHALL remember the server's Keycloak issuer and desktop client id with the server, whichever way the server was chosen (typed address or "Open in app" link). At the next start an app with a stored session and these remembered values MUST resume the session without asking to sign in, also when the server cannot be reached. This does not apply where "Token storage" keeps tokens in memory only.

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
- **WHEN** a user signed in on step 2 of the setup wizard and quit before Done
- **THEN** at the next start the app is signed in and the wizard continues at the Notifications step, not at Sign in

### Requirement: When the app asks to sign in again
At start or later the app SHALL ask to sign in again only when no session is stored, the stored session cannot be read from the keychain, the server refuses the session's refresh, or the server ends the session (signed out elsewhere or revoked). In each case it shows the sign-in step for the same server and keeps the server, issuer and client id.

#### Scenario: Session ended at the server
- **WHEN** the app starts and the server refuses the stored session's refresh
- **THEN** the app forgets the stored token and shows the sign-in step for the same server

#### Scenario: Keychain cannot be read
- **WHEN** the app starts and the OS keychain refuses to return the stored session
- **THEN** it shows the sign-in step for the same server and a notice that sign-in could not be read from the keychain

### Requirement: Remembered sign-in values are checked at start
At start the app SHALL use a remembered issuer only if it passes the same checks as at sign-in (same origin as the server address, `https`, path under `/auth/`). An app that has a server but no valid remembered issuer or client id SHALL take them from the server's public config it already reads at start, with the same checks, remember them and resume the stored session. When that config cannot be read, the app SHALL keep the stored token and show the sign-in step; version outcomes follow "Server API compatibility".

#### Scenario: Install from before the fix
- **WHEN** the app starts with a server remembered but no issuer or client id, a valid session in the keychain, and the server reachable
- **THEN** it takes the issuer and client id from the server's public config, remembers them, and is signed in without a sign-in step, with one config read at that start

#### Scenario: Server down during the repair
- **WHEN** the same app starts while the server cannot be reached
- **THEN** it shows the sign-in step for that server, keeps the stored token, and at the next start with the server reachable it is signed in without a sign-in step

#### Scenario: Remembered issuer on another host
- **WHEN** the settings hold the issuer `https://login.other.example/auth/realms/keyconnect` for the server `https://keyconnect.example.com`
- **THEN** the app does not send the stored token to that issuer; it reads the server's public config and uses its issuer if that passes the checks

#### Scenario: Incompatible server during the repair
- **WHEN** an app from before the fix starts and the server's API major does not match the app's
- **THEN** it shows "Your server and app versions don't match" and keeps the stored token

### Requirement: Changing the server clears its sign-in values
When the server address changes (an "Open in app" link for another server, accepted), the app SHALL forget the previous server's issuer and client id before anything else, so a later start never uses one server's issuer with another server's session.

#### Scenario: Switch then quit before signing in
- **WHEN** the app was signed in to `https://a.example.com`, accepts a link to `https://b.example.com`, and quits before signing in there
- **THEN** at the next start it holds no issuer for `https://b.example.com`, sends no stored token to `https://a.example.com`'s issuer, and shows the sign-in step for `https://b.example.com`

### Requirement: A new sign-in replaces the stored session
When the app signs in to a server for which a session is already stored, it SHALL keep the new session and revoke the previous one at the server (best effort, retried like "Sign out while offline"), so repeated sign-ins do not leave offline sessions behind.

#### Scenario: Sign in again
- **WHEN** a session for `https://keyconnect.example.com` is stored and the user signs in to the same server again
- **THEN** the new session is stored and the previous offline session is revoked at the server

## MODIFIED Requirements

### Requirement: Open in app link needs confirmation
The app SHALL accept `keyconnect://open?server=<https address>` links and read only the server address from them. On the first use of a server the app MUST show that server's host name and ask the user to confirm before connecting. A server the app has signed in to SHALL be remembered as used, so a later link to it connects without asking again. A link to a non-HTTPS address MUST be refused.

#### Scenario: First Open in app
- **WHEN** the app receives `keyconnect://open?server=https://keyconnect.example.com` for a server it has never used
- **THEN** it shows "Connect to keyconnect.example.com?" and connects only after the user confirms

#### Scenario: Second link to a used server
- **WHEN** the user signed in to `https://keyconnect.example.com` through a link, signed out, and later opens another link to the same server
- **THEN** the app goes to sign-in for keyconnect.example.com without asking "Connect to keyconnect.example.com?"

#### Scenario: Plain HTTP link
- **WHEN** the app receives `keyconnect://open?server=http://keyconnect.example.com`
- **THEN** it refuses the link and does not contact that address
