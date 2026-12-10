# Spec Delta

## MODIFIED Requirements

### Requirement: Open in app link needs confirmation
The app SHALL accept `keyconnect://open?server=<https address>` links and read only the server address from them. On the first use of a server the app MUST show that server's host name and ask the user to confirm before connecting; while an account is active this is the "Switch to <host>?" prompt ("Switching to another server"), not a second prompt. A server the app has signed in to SHALL be remembered as used, so a later link to it while no account is active connects without asking again. A link to a non-HTTPS address MUST be refused.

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

### Requirement: Token storage
The app SHALL keep one refresh token per remembered account in the OS keychain and in no file. A token MUST only ever be sent to the server and issuer of its own account: The app's screens call the API with the active account's token only; a notification action ("Only the active account is live") uses its own account's token on that account's server; a revoke uses only the revoked account's own issuer. On Linux without a secret service, the app MUST keep tokens in memory only, ask the user to sign in at each start and show a notice that sign-in cannot be remembered on this computer; remembered accounts stay listed, each showing "Sign in".

#### Scenario: Linux without secret service
- **WHEN** the AppImage starts on a Linux desktop with no secret service
- **THEN** the app shows the notice, asks the user to sign in and writes no token to disk

#### Scenario: Two accounts in the keychain
- **WHEN** the app holds accounts "Ben Miller" on `https://kc.localhost:8443` (active) and "Ben Miller" on `https://keyconnect.example.com`
- **THEN** the keychain holds one entry per account, the screens' API calls carry only the kc.localhost token, and the keyconnect.example.com token is sent to no kc.localhost address

#### Scenario: Linux accounts without secret service
- **WHEN** the AppImage starts with two remembered accounts and no secret service
- **THEN** both accounts are listed showing "Sign in" and no token is read from or written to disk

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
- **WHEN** a user signed in on step 2 of the setup wizard and quit before Done
- **THEN** at the next start the app is signed in and the wizard continues at the Notifications step, not at Sign in

### Requirement: Remembered sign-in values are checked at start
At start and at each switch the app SHALL use an account's remembered issuer only if it passes the same checks as at sign-in (same origin as that account's server, `https`, path under `/auth/`). An account with no valid remembered issuer or client id SHALL take them from its server's public config, with the same checks, remember them on that account only and resume its stored session. When that config cannot be read, the app SHALL keep the stored token and show the sign-in for that account; version outcomes follow "Server API compatibility".

#### Scenario: Install from before the fix
- **WHEN** the app starts with a server remembered but no issuer or client id, a valid session in the keychain, and the server reachable
- **THEN** it takes the issuer and client id from the server's public config, remembers them, and is signed in without a sign-in step, with one config read at that start

#### Scenario: Server down during the repair
- **WHEN** the same app starts while the server cannot be reached
- **THEN** it shows the sign-in step for that server, keeps the stored token, and at the next start with the server reachable it is signed in without a sign-in step

#### Scenario: Remembered issuer on another host
- **WHEN** the settings hold the issuer `https://login.other.example/auth/realms/keyconnect` for an account on `https://keyconnect.example.com`
- **THEN** the app does not send the stored token to that issuer; it reads the server's public config and uses its issuer if that passes the checks

#### Scenario: Incompatible server during the repair
- **WHEN** an app from before the fix starts and the server's API major does not match the app's
- **THEN** it shows "Your server and app versions don't match" and keeps the stored token

### Requirement: When the app asks to sign in again
At start, or later for the active account, the app SHALL ask to sign in again only when no session is stored for that account, its stored session cannot be read from the keychain, the server refuses the session's refresh, or the server ends the session (signed out elsewhere or revoked); a refusal during a switch follows "A failed switch keeps the current account". In each case it keeps the account in the list showing "Sign in", keeps its server, issuer and client id, and shows the "Signed-out screen", where that account comes first as the most recently used.

#### Scenario: Session ended at the server
- **WHEN** the app starts and the server refuses the stored session's refresh
- **THEN** the app forgets the stored token and shows "Sign in to KeyConnect" with that account first, showing "Sign in"

#### Scenario: Keychain cannot be read
- **WHEN** the app starts and the OS keychain refuses to return the stored session
- **THEN** it shows "Sign in to KeyConnect" with that account first and a notice that sign-in could not be read from the keychain

### Requirement: A new sign-in replaces the stored session
When the app signs in as an account it already holds (same server, same user id from `/api/app/me`), it SHALL keep the new session on that account and revoke the previous one at the server (best effort, retried as in "Sign out while offline"), so repeated sign-ins do not leave offline sessions behind. A sign-in as another person on the same server adds an account and revokes nothing. A sign-in counts only once `/api/app/me` answers for the new session; otherwise the app revokes the new session and shows the error, or the must-update message for 426 ("Server API compatibility"). Sign-ins from Add account and from a row showing "Sign in" use a fresh login, so the sign-in page asks which person. A sign-in started from a row whose person is not yet known fills that row; there are never two rows for one person on one server. This applies to every sign-in path: Add account, a row showing "Sign in", "Open in app" and the setup wizard, which never removes accounts.

#### Scenario: Sign in again
- **WHEN** a session for Ben on `https://keyconnect.example.com` is stored and Ben signs in to the same server again
- **THEN** the new session is stored and the previous offline session is revoked at the server

#### Scenario: Another person on the same server
- **WHEN** Ben is signed in on `https://kc.localhost:8443` and Priya Raman signs in there through Add account
- **THEN** the list holds both accounts, Priya's is active, and Ben's offline session is not revoked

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

## ADDED Requirements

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

## REMOVED Requirements

### Requirement: Changing the server clears its sign-in values
**Reason**: Sign-in values are kept per account, so one server's issuer can no longer be paired with another server's session; clearing them only forced a needless sign-in.
**Migration**: "Switch between accounts" keeps the guarantee (no start or switch uses one account's issuer or token with another server) and its "Quit during a sign-in on a new server" scenario replaces the removed one.

### Requirement: Sign in again keeps the server
**Reason**: Replaced by "Signed-out screen", which lists remembered accounts and shows the server only as small text.
**Migration**: The finished-setup rule (no setup steps, settings kept) moves to "Signed-out screen"; a first run that has not reached Done keeps the wizard ("Setup wizard").

### Requirement: Change server only on purpose
**Reason**: Changing the server is no longer a separate control; another server is reached through Add account ("Other server"), an "Open in app" link, or "Run setup again", each adding or replacing an account per "A new sign-in replaces the stored session".
**Migration**: Typed addresses still follow "Typed server address rules" and "Server discovery before sign-in" from the Add account Server field.

### Requirement: Sign in as someone else
**Reason**: Merged into Add account, which uses the same fresh browser sign-in and now keeps the previous person's account instead of revoking it.
**Migration**: Use Add account; Sign out removes an account that is no longer wanted.
