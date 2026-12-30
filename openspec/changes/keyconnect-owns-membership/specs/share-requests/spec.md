# Spec Delta

## MODIFIED Requirements

### Requirement: Group change ends sharing ties
When a user changes home group, is suspended, loses their home group, or their home group is deleted (see `identity`), the system SHALL end every gift the user gives or receives, close the user's open asks and asks to the user's accounts, and clear the user's queue and pins. When only an ask-only membership ends (the user leaves it, or the group is deleted), only the gifts and asks between the user and that group's members SHALL end.

#### Scenario: Ana moves group
- **WHEN** Ana, who gives Tomás 10% and has a waiting ask to Ben, moves from group "platform" to group "data"
- **THEN** Tomás's gift from Ana ends and leaves his queue
- **AND** Ana's ask to Ben is closed
- **AND** Ana's queue holds only her own accounts and the new group's spare tokens

#### Scenario: Added to a second group
- **WHEN** Priya, who receives 20% from Ben and has a waiting ask to Kenji, is added to a second group as her new home group, so she loses "platform" as home
- **THEN** Priya's gift from Ben ends, her ask to Kenji is closed and her queue is cleared

#### Scenario: Back in one group
- **WHEN** Priya then gets her home group back
- **THEN** her API keys work again
- **AND** her gift from Ben and her ask to Kenji do not come back, and she may ask again

#### Scenario: Ask-only link ends
- **WHEN** Ana leaves her ask-only group "design"
- **THEN** her gifts with "design" members end and those asks close; her "platform" gifts stay
