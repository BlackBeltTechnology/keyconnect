## MODIFIED Requirements

### Requirement: Keycloak realm session values are fixed
The realm SHALL be deployed with access token lifetime 5 minutes, SSO session idle 8 hours, SSO session max 30 days, remember-me idle 30 days and max 30 days, offline session idle 90 days with no offline session max lifespan, and "Revoke refresh token" on realm-wide. The offline values apply to the desktop app, which refreshes its session at least daily while it runs (desktop-client "Sessions are kept alive in the background"), so its session ends only when the person signs out, a device is revoked, an admin suspends the person, or the app has not run for 90 days.

#### Scenario: Realm values applied
- **WHEN** a fresh stack starts
- **THEN** the realm reports access token lifetime 5 minutes, SSO idle 8 hours, SSO max 30 days, remember-me idle and max 30 days, offline idle 90 days, offline max lifespan off and "Revoke refresh token" on

#### Scenario: Existing realm gets the offline values
- **WHEN** realm-sync applies the realm file to a realm imported by an older release
- **THEN** the realm reports offline idle 90 days and offline max lifespan off, and existing offline sessions keep working

## ADDED Requirements

### Requirement: Offline sessions survive upgrades and restarts
A Keycloak restart, a Keycloak image upgrade, a realm-sync run and `deploy.sh upgrade` MUST NOT end desktop offline sessions. realm-sync SHALL never delete clients, keys or components. A restore of a Keycloak database backup returns sessions to the backup's state; the deploy guide SHALL say that apps which refreshed after the backup must sign in again while "Revoke refresh token" is on.

#### Scenario: Keycloak restart
- **WHEN** a desktop app signed in, then Keycloak restarts
- **THEN** the app's next refresh succeeds and its next `/api/app/me` call answers 200

#### Scenario: Upgrade
- **WHEN** a desktop app signed in, then the operator runs `deploy.sh upgrade`
- **THEN** the app's offline session still exists in Keycloak, its next refresh succeeds and `/api/app/me` answers 200
