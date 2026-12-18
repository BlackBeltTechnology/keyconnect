## MODIFIED Requirements

### Requirement: Keycloak realm session values are fixed
The realm SHALL be deployed with access token lifetime 5 minutes, SSO session idle 8 hours, SSO session max 30 days, remember-me idle 30 days and max 30 days, offline session idle 90 days with no offline session max lifespan, and "Revoke refresh token" on realm-wide. The offline values apply to the desktop app, which refreshes its session at least daily while it runs (desktop-client "Sessions are kept alive in the background"), so its session ends only when the person signs out, a device is revoked, an admin suspends the person, or the app has not run for 90 days.

#### Scenario: Realm values applied
- **WHEN** a fresh stack starts
- **THEN** the realm reports access token lifetime 5 minutes, SSO idle 8 hours, SSO max 30 days, remember-me idle and max 30 days, offline idle 90 days, offline max lifespan off and "Revoke refresh token" on

#### Scenario: Existing realm gets the offline values
- **WHEN** realm-sync applies the realm file to a realm imported by an older release
- **THEN** the realm reports offline idle 90 days and offline max lifespan off, and existing offline sessions keep working

### Requirement: Refresh tokens rotate and refresh single-flight
Refresh tokens SHALL rotate with reuse detection (`revokeRefreshToken` on, `refreshTokenMaxReuse` 1): an old refresh token may be used once more, so a client that lost the answer to a refresh (network cut, sleep) or could not save the new token can retry with the token it still holds; any further use of it is refused with `invalid_grant`. The backend-for-frontend SHALL refresh single-flight per session through a Redis lock shared by all keyconnect-api replicas, with a 10 second lock TTL. A waiter SHALL re-read once after the lock frees or expires and, still without a fresh token, answer a retryable 503. The desktop app's Rust client single-flight per session, so parallel requests at token expiry cause one refresh.

#### Scenario: Lost refresh answer retried
- **WHEN** the desktop app refreshes, never receives the answer, and refreshes again with the same refresh token
- **THEN** the retry succeeds and the person stays signed in

#### Scenario: Old refresh token reused
- **WHEN** a refresh token that was already used twice is sent to Keycloak again
- **THEN** the refresh is rejected with `invalid_grant`

#### Scenario: Parallel requests at expiry
- **WHEN** 5 web requests of one session arrive at the same moment just after the access token expired
- **THEN** the backend-for-frontend sends one refresh to Keycloak and all 5 requests succeed

#### Scenario: Parallel requests on two replicas
- **WHEN** 2 requests of one session reach 2 different keyconnect-api replicas just after the access token expired
- **THEN** one refresh is sent to Keycloak, under the shared Redis lock, and both requests succeed

#### Scenario: Lock holder dies mid-refresh
- **WHEN** the replica holding the refresh lock is killed before it stores the new token
- **THEN** the lock expires after 10 seconds, the waiting request re-reads once, finds no fresh token and answers a retryable 503

## ADDED Requirements

### Requirement: Offline sessions survive upgrades and restarts
A Keycloak restart, a Keycloak image upgrade, a realm-sync run and `deploy.sh upgrade` MUST NOT end desktop offline sessions. realm-sync SHALL never delete clients, keys or components. A restore of a Keycloak database backup returns sessions to the backup's state; the deploy guide SHALL say that apps which refreshed after the backup must sign in again while "Revoke refresh token" is on.

#### Scenario: Keycloak restart
- **WHEN** a desktop app signed in, then Keycloak restarts
- **THEN** the app's next refresh succeeds and its next `/api/app/me` call answers 200

#### Scenario: Upgrade
- **WHEN** a desktop app signed in, then the operator runs `deploy.sh upgrade`
- **THEN** the app's offline session still exists in Keycloak, its next refresh succeeds and `/api/app/me` answers 200
