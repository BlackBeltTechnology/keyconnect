# Spec Delta

## MODIFIED Requirements

### Requirement: Keycloak events reach KeyConnect only signed and internally
The Keycloak event listener SHALL call keyconnect-api `/internal/keycloak-events` only on the deployment's internal network, at the keyconnect-api address setting. Each call is signed with an HMAC over the body using a shared secret. keyconnect-api SHALL reject and log any call without a valid signature. Each accepted event SHALL only trigger a re-read of that user's current memberships and status from the Keycloak admin API, so a replayed event is harmless. The edge SHALL answer 404 for `/internal/*`.

#### Scenario: Replayed event is harmless
- **WHEN** a captured valid event "add Ana to platform" is replayed after Ana was moved to "data"
- **THEN** keyconnect-api re-reads Ana's memberships from Keycloak and Ana stays in "data"

#### Scenario: Unsigned event rejected
- **WHEN** a container on the internal network posts a group-change event to `/internal/keycloak-events` without a signature
- **THEN** keyconnect-api rejects it, logs the rejection and changes no membership

#### Scenario: Event path not reachable from outside
- **WHEN** a client on the internet requests `https://<domain>/internal/keycloak-events`
- **THEN** the edge answers 404

## ADDED Requirements

### Requirement: External Keycloak prerequisites
KeyConnect SHALL run against a Keycloak it did not deploy when that Keycloak has:
- the `keyconnect-events` SPI jar and KeyConnect login theme of the same release;
- `/auth` as its relative path;
- a network path to keyconnect-api's internal address.

The `keyconnect` realm SHALL be applied by `realm-sync`. Preflight MUST fail when any prerequisite is missing.

#### Scenario: SPI missing
- **WHEN** the setup points at an external Keycloak that does not list `keyconnect-events` among its event listeners
- **THEN** preflight fails before start and names the missing listener and the doc page for installing it

#### Scenario: External Keycloak ready
- **WHEN** the external Keycloak has the SPI, theme and `/auth` path and `realm-sync` has run
- **THEN** sign-in, group events and the admin console on the Keycloak admin host work as with the bundled Keycloak
