# Spec Delta

## ADDED Requirements

### Requirement: Passkey offer after sign-up
After signing up on Keycloak's page a person SHALL be offered a passkey, without typing the new password again when Keycloak allows
it; "Not now" SHALL continue to where they were going. Otherwise the offer SHALL come at the next password sign-in.

#### Scenario: Not now
- **WHEN** a new person clicks "Not now"
- **THEN** they land signed in on the page they came from
