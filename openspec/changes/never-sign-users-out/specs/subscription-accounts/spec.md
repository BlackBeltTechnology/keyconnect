## MODIFIED Requirements

### Requirement: Accounts of a disabled owner
When the owner is suspended in KeyConnect, the owner's accounts SHALL pause and MUST NOT be routed to, and gifts given from them SHALL end. Keep-alive refresh SHALL continue for as long as the suspension lasts, so the provider login stays alive. When the user is restored, the accounts SHALL resume without a new provider sign-in.

#### Scenario: Owner disabled
- **WHEN** a realm admin suspends Ana while her "Claude Pro" gives Tomás 10%
- **THEN** "Claude Pro" is paused, no request is routed to it and Tomás's gift ends
- **AND** keep-alive refreshes keep its login alive

#### Scenario: Disabled for longer than 30 days
- **WHEN** Ana has been suspended for 31 days and "Claude Pro" reaches its keep-alive time
- **THEN** the keep-alive refresh runs

#### Scenario: Owner enabled again
- **WHEN** a realm admin restores Ana 45 days after suspending her
- **THEN** "Claude Pro" is active again and can be routed to, without a new sign-in

## ADDED Requirements

### Requirement: No automatic disconnect
Only the owner, a group admin (for a group account) or a realm admin SHALL disconnect an account. No job, reconcile, migration, membership change or missing LiteLLM deployment SHALL disconnect an account, delete its stored credentials or make it need a new provider sign-in; such an event SHALL pause the account (naming who or what paused it) and keep its login alive.

#### Scenario: Deployment missing in LiteLLM
- **WHEN** reconcile finds Ana's "Claude Pro" deployment missing after KeyConnect's last successful write to it
- **THEN** the deployment is recreated, "Claude Pro" shows "Paused by an admin", its stored tokens are kept and refreshed, and Ana is not asked to sign in or reconnect

#### Scenario: Owner leaves the group
- **WHEN** Ana leaves her home group
- **THEN** her accounts are paused by KeyConnect, keep their stored tokens and are refreshed

#### Scenario: Migrations keep accounts
- **WHEN** the database is upgraded through every migration
- **THEN** no account row or stored credential is deleted and no account status changes

### Requirement: Long refresh failure never asks to sign in
A refresh that keeps failing with anything other than `invalid_grant` SHALL keep the account in "refresh failing" and retry with backoff (30 seconds doubling to 15 minutes) for as long as it fails; it MUST NOT turn into "needs login", however long it lasts or after the access token expired.

#### Scenario: Provider down for three days
- **WHEN** every refresh of Ben's account fails with HTTP 503 for 3 days
- **THEN** the account stays "refresh failing", is not routed to, is retried at least every 15 minutes, and Ben is not asked to sign in
- **AND** the first successful refresh makes it active again
