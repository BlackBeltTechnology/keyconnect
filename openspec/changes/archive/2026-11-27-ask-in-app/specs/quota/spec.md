# Spec Delta

## MODIFIED Requirements

### Requirement: Who the gate may serve
The gate SHALL serve requests from the caller's own home group (see `identity`), and from another group's account only for a gift the caller received from it (ask-only groups). With sharing on it SHALL serve the owner, gift receivers within their gift and others within the limit or the leftovers. With sharing off it SHALL serve only the owner and receivers of active gifts.

#### Scenario: Sharing off
- **WHEN** "GLM Coding Plan" has sharing off and Tomás has an active 10% gift on it
- **THEN** Ben (owner) and Tomás are served by it
- **AND** Priya, without a gift, is not

#### Scenario: Other group has room
- **WHEN** every account in the caller's group is closed and an account in another group has room, with no gift to the caller
- **THEN** the request is not served by the other group's account

#### Scenario: Gift from an ask-only group
- **WHEN** Kenji of "design" gives Ana (home "platform", ask-only "design") 10% of "GPT Team"
- **THEN** Ana's requests are served by "GPT Team" within her 10% and never beyond it through the group's limit or leftovers
