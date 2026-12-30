# Spec Delta

## ADDED Requirements

### Requirement: The email is the sign-in name
Sign-up SHALL ask for email, first name, last name and password, and no username (Keycloak `registrationEmailAsUsername`,
brought to existing servers by realm-sync). An empty field SHALL read "Fill in every field.". A person who has another
username keeps it and SHALL sign in with it or their email, until their Keycloak profile is edited; then the email only.

#### Scenario: Sign-up
- **WHEN** Nora opens "Create your account"
- **THEN** there is no Username field, and she later signs in with her email

#### Scenario: Older account
- **WHEN** realm-sync updates a server where Ana's username is "ana"
- **THEN** she signs in with "ana" and with her email

### Requirement: Group admin role grants nothing in Keycloak
The `keyconnect-group-admin` role SHALL be a KeyConnect record (membership) and SHALL grant no Keycloak rights. Group
admin writes SHALL change only KeyConnect records, after keyconnect-api has checked the group admin's scope.

#### Scenario: Group admin in the Keycloak console
- **WHEN** group admin Kenji tries to open Keycloak's admin console
- **THEN** no public host serves it, and his Keycloak account has no admin rights

#### Scenario: Group admin write stays in KeyConnect
- **WHEN** Kenji removes an ask-only member of "design"
- **THEN** only KeyConnect's records change and Keycloak receives no call

### Requirement: Losing the group admin role or home group ends group admin rights
When a group admin loses the `keyconnect-group-admin` role or their home group changes, their group-admin rights SHALL end
in the same request. On a home group change KeyConnect SHALL remove the role and audit it, so a moved group admin never
becomes admin of the new group by accident. Invites and invite links they made SHALL stay valid until answered,
revoked or expired, listed as "Made by a former group admin".

#### Scenario: Home group changes
- **WHEN** a realm admin gives Kenji, group admin of "design", home group "platform"
- **THEN** his `keyconnect-group-admin` role is removed and audited in the same request, and his group-admin routes answer 403
- **AND** his pending invite to Ana for "design" can still be accepted
