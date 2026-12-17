# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Admin hostnames are settings`
- TO: `### Requirement: Admin hostname is a setting`

## MODIFIED Requirements

### Requirement: Admin hostname is a setting
The LiteLLM admin hostname SHALL be a full-hostname setting with default `gateway.<domain>`. There SHALL be no Keycloak admin hostname setting.

#### Scenario: Custom admin hostnames
- **WHEN** the LiteLLM admin hostname setting is `llm-admin.corp.example`
- **THEN** the gate's admin origin uses that name and `gateway.<domain>` is not used

## ADDED Requirements

### Requirement: First admin email setting
`KEYCONNECT_FIRST_ADMIN_EMAIL` SHALL be an optional setting naming the email that becomes the first realm admin
(membership). Preflight SHALL warn when it is empty and no realm admin exists.

#### Scenario: Fresh install without the setting
- **WHEN** a fresh install starts without `KEYCONNECT_FIRST_ADMIN_EMAIL`
- **THEN** preflight warns "No admin yet: set KEYCONNECT_FIRST_ADMIN_EMAIL" and the stack starts
