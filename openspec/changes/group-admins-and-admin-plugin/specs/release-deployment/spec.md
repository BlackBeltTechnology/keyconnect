# Spec Delta

## MODIFIED Requirements

### Requirement: Auth gate on admin hosts
The edge SHALL apply its auth check against keyconnect-api `/internal/authz` only to the LiteLLM admin host (default `gateway.<domain>`). The gate allows a request only when all of these hold:
- it carries that host's session from OIDC client `kc-gate`;
- the user holds KeyConnect's `keyconnect-admin` role and is not suspended (membership);
- the admin's second check is within the period: `acr` 2 in this sign-in, or a recorded second check younger than `KEYCONNECT_ADMIN_CHECK_DAYS` (web-security);
- the user signed in within 12 hours (`max_age`).

LiteLLM UI password, virtual key and master key login MUST be blocked at the gate.

#### Scenario: Member opens the gateway host
- **WHEN** a signed-in member without `keyconnect-admin` opens `https://gateway.<domain>/ui`
- **THEN** the auth gate refuses with HTTP 403 and the request does not reach LiteLLM

#### Scenario: Admin management call
- **WHEN** an admin with a valid `gateway.<domain>` session requests `GET https://gateway.<domain>/key/list`
- **THEN** the request reaches LiteLLM

#### Scenario: LiteLLM UI signs in with SSO
- **WHEN** an admin passes the gate and opens `https://gateway.<domain>/ui`
- **THEN** LiteLLM's UI signs in through its own SSO with Keycloak client `litellm-admin` without asking for a password again

#### Scenario: Admin without second factor
- **WHEN** an admin whose last second check is 31 days old and whose token `acr` shows a password sign-in requests `https://gateway.<domain>/ui`
- **THEN** the gate refuses and sends the admin to Keycloak for one code or a passkey

### Requirement: Second factor level at the gate
The gate SHALL use Keycloak's step-up level mapping: level 1 is one check (passkey or password); level 2 is a passkey sign-in with user verification, or a password plus an authenticator code. A passkey sign-in SHALL reach level 2 on its own. The gate SHALL record the time of each level-2 sign-in per admin and accept level 1 while that record is younger than `KEYCONNECT_ADMIN_CHECK_DAYS`.

#### Scenario: Password only
- **WHEN** an admin's gate token carries `acr` "1" and their last recorded second check is 31 days old
- **THEN** the gate refuses `https://gateway.<domain>/ui` and asks Keycloak for level 2 (one code or a passkey)

#### Scenario: Passkey only
- **WHEN** an admin opens `https://gateway.<domain>/ui` and signs in with a passkey alone
- **THEN** Keycloak issues `acr` "mfa" (level 2) without asking for a password or code and the gate opens LiteLLM

#### Scenario: Password and code
- **WHEN** an admin with an authenticator app whose last second check is 31 days old signs in with a password
- **THEN** Keycloak asks for one code, the gate records the check, and for the next 30 days no code is asked
