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

## ADDED Requirements

### Requirement: A failed start says why
keyconnect-api refusing a wrong settings file SHALL log the mistakes as its last lines, with no traceback, and SHALL NOT
start its reconcile before the file is read. `deploy.sh` SHALL print the last error lines of a module that does not become healthy.
`deploy.sh up` SHALL start a container that failed before afresh, so neither its old state nor its old log is judged. A YAML
mistake SHALL name the line and the reason, without the file's values.

#### Scenario: Mistake in seed.yaml
- **WHEN** an operator runs `deploy.sh up` with a sharing limit of 500 in `seed.yaml`
- **THEN** the command fails and its output names the file and the field

#### Scenario: Corrected seed.yaml
- **WHEN** the operator corrects the file and runs `deploy.sh up` again while the old container still restarts
- **THEN** this first run succeeds

#### Scenario: YAML mistake
- **WHEN** line 5 follows a brace that was opened on line 4 and never closed
- **THEN** the output says "line 5: not valid YAML", why, and "check from line 4 on"

### Requirement: Settings file seeds a new server
A new server SHALL take its settings from `seed.yaml` in the setup's config folder (`KEYCONNECT_CONFIG_DIR`), so nobody sets it
up by hand in the admin site. Without that file it SHALL use the default file in the image. The admin site and web client
SHALL have no page or button for it.

#### Scenario: New server with a file
- **WHEN** an operator writes groups "platform" and "design" with their rules in `seed.yaml` and runs `deploy.sh up` on a new server
- **THEN** both groups exist with these rules before the first sign-in, and "Welcome to KeyConnect" only asks the first admin which group is theirs

#### Scenario: No file
- **WHEN** an operator starts a new server without a `seed.yaml`
- **THEN** it starts with the default file from the image, and the first admin creates the first group

### Requirement: What the settings file holds
The file SHALL hold the invite link maximum, groups with their sharing rules, model short names and timeouts, and API-key
providers shared with all groups. Every deployment example, except the two for tests and staging, SHALL ship an editable copy with a comment on each field.

#### Scenario: Copied example
- **WHEN** an operator copies the `single-host` example
- **THEN** `config/seed.yaml` is there, every field has a comment, and it starts a server without being edited

### Requirement: Seed runs once and never overwrites
Until the server has its first group, each start SHALL read the file and apply it when it changed since it was last applied, in one
database transaction, by exactly one keyconnect-api replica, with one audit row "Settings loaded from file". An unchanged file SHALL
NOT be applied again. Once a group exists or existed, starts SHALL ignore the file and log that they did.

#### Scenario: First start with an unedited file
- **WHEN** an operator starts a new server with the shipped `seed.yaml`, then writes two groups into it and restarts before anyone made a group
- **THEN** both groups exist

#### Scenario: Restart after an admin's change
- **WHEN** an admin changes "platform"'s highest limit from 70% to 80% and the server restarts with `seed.yaml` still saying 70%
- **THEN** the limit stays 80%

#### Scenario: Upgrade of a running server
- **WHEN** a server with groups is upgraded to the first release with seeding
- **THEN** nothing changes and the log says the settings file was ignored because the server is already set up

### Requirement: A wrong settings file stops the first start
The file SHALL be checked completely before anything is written, with the same rules as the admin site. An unknown field, a wrong
value or a missing key file SHALL stop the first start with the field's path and the reason, and leave the database unchanged.

#### Scenario: Limit out of range
- **WHEN** `groups[0].rules.defaultLimit` is 90 and `highestLimit` is 70
- **THEN** keyconnect-api does not start, its log names `groups[0].rules.defaultLimit` and the allowed range, and no group exists

### Requirement: Settings file holds no secrets
`seed.yaml` SHALL NOT accept a key, password or token as a value. A shared provider SHALL name a `keyFile` in the same folder; a path
outside the folder SHALL be refused. Keys SHALL NOT appear in logs, errors or the audit log.

#### Scenario: Shared provider from the file
- **WHEN** `seed.yaml` lists DeepSeek with `keyFile: deepseek.key` and a weekly budget of 100 USD
- **THEN** the provider is connected for all groups with that budget, stored encrypted, once LiteLLM is reachable

#### Scenario: Key pasted into the file
- **WHEN** a provider entry has the field `key`
- **THEN** the first start stops with "put the key in a file and name it in keyFile" and does not print the value

### Requirement: Operator writes the settings file from a running server
`jobs settings-export` in a keyconnect-api container SHALL print the running server's settings as a `seed.yaml`, with the names of the
key files to provide and without people, accounts, keys or usage.

#### Scenario: Second server with the same settings
- **WHEN** the operator runs the export on one server and uses the file on a new one with the named key files
- **THEN** the new server has the same groups, rules, short names, timeouts and shared providers

### Requirement: Moving to new hardware is documented
The docs site SHALL have a page "Move to a new server", linked from the README, with two ways: a full copy (backup, `.env`, backup key and
setup folder; people keep their sign-in, keys and accounts) and settings only (`seed.yaml`), and a table of what each keeps.
It SHALL also say what a new server on the operator's own Postgres needs: all three databases, the same `.env`, public URL and release or newer.

#### Scenario: Full copy
- **WHEN** an operator follows the full copy steps on new hardware with the same public URL
- **THEN** people sign in with their existing passkeys and passwords, and API keys and connected accounts work unchanged

#### Scenario: Own databases
- **WHEN** an operator reads how to start a new server on databases that already hold a server's data
- **THEN** the page says that the same `.env` is needed, that `seed.yaml` is ignored, and to stop the old server first
