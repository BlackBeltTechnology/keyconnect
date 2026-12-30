## MODIFIED Requirements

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

## ADDED Requirements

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
