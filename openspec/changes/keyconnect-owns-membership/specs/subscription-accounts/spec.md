# Spec Delta

## MODIFIED Requirements

### Requirement: Own accounts follow a group change
When the owner moves to another home group, their own accounts SHALL move with them to the new group (as part of the group change defined in `identity`) and MUST NOT serve members of the old group afterwards. When the owner's group is deleted, or the owner loses their home group, their accounts SHALL be paused and the owner notified; they SHALL resume when the owner has a home group again.

#### Scenario: Ana moves group
- **WHEN** Ana, owner of "Claude Pro", moves from group "platform" to group "data"
- **THEN** "Claude Pro" belongs to group "data"
- **AND** no request from a "platform" member is served by it

#### Scenario: Group deleted
- **WHEN** a realm admin deletes group "platform" while Ana owns "Claude Pro" in it
- **THEN** "Claude Pro" is paused and no request is routed to it
- **AND** Ana is notified

#### Scenario: Added to a second group
- **WHEN** Ana, owner of "Claude Pro" in group "platform", is added to group "data" as an ask-only member
- **THEN** "Claude Pro" stays active in "platform" and serves no "data" member except through a gift

#### Scenario: Back in one group
- **WHEN** Ana, whose home group was removed, gets home group "platform" again
- **THEN** "Claude Pro" resumes in group "platform" with its sharing settings unchanged

### Requirement: Accounts of a disabled owner
When the owner is suspended in KeyConnect, the owner's accounts SHALL pause and MUST NOT be routed to, and gifts given from them SHALL end. Keep-alive refresh SHALL continue for 30 days after the suspension and then stop. When the user is restored, the accounts SHALL resume.

#### Scenario: Owner disabled
- **WHEN** a realm admin suspends Ana while her "Claude Pro" gives Tomás 10%
- **THEN** "Claude Pro" is paused, no request is routed to it and Tomás's gift ends
- **AND** keep-alive refreshes keep its login alive for 30 days

#### Scenario: Disabled for longer than 30 days
- **WHEN** Ana has been suspended for 31 days
- **THEN** no keep-alive refresh runs for "Claude Pro"

#### Scenario: Owner enabled again
- **WHEN** a realm admin restores Ana 12 days after suspending her
- **THEN** "Claude Pro" is active again and can be routed to
