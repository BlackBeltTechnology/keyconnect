# Spec Delta

## ADDED Requirements

### Requirement: Passkey offer after sign-up
After signing up on Keycloak's page a person SHALL be offered a passkey without typing the new password again; "Not now" SHALL
continue to where they were going. The page SHALL ask for no passkey name (browser, system and time make one) and SHALL NOT show
"Sign out from other devices". A sign-up SHALL count as one check (level 1), never as an admin's second check (level 2).

#### Scenario: Passkey added after sign-up
- **WHEN** a new person opens an invite link, signs up and clicks "Add a passkey"
- **THEN** they land signed in, in the group, without typing the new password again, and can sign in with only the passkey next time

#### Scenario: Existing install
- **WHEN** an install from before this change is updated
- **THEN** `realm-sync` gives its realm the new sign-up flow, and users, passwords and groups stay

#### Scenario: Sign-up is not a second check
- **WHEN** a sign-in that asks for level 2 goes through the sign-up page
- **THEN** Keycloak reports level 1 for it, and the admin site still asks for the second check

#### Scenario: Not now
- **WHEN** a new person clicks "Not now"
- **THEN** they land signed in on the page they came from
