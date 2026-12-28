# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Three hosts with TLS`
- TO: `### Requirement: Two hosts with TLS`

## MODIFIED Requirements

### Requirement: Path routing on the main host
On `<domain>` the edge SHALL route as follows:
- `POST` `/v1/responses`, `/v1/chat/completions` and `/v1/messages` to LiteLLM;
- `POST /v1/messages/count_tokens`, `GET /v1/models` and `GET /v1/models/{id}` to keyconnect-api;
- every other `/v1` path or method to HTTP 404;
- `/auth/*` to Keycloak;
- `/internal/*` to HTTP 404;
- every other path to keyconnect-api.

Matchers MUST be segment-exact (`/api/*`). These rules belong to the edge route contract and hold for any edge implementation.

#### Scenario: Model list goes to keyconnect-api
- **WHEN** a client requests `GET https://<domain>/v1/models` and `GET https://<domain>/v1/models/anthropic/claude-sonnet-4-5`
- **THEN** both are answered by keyconnect-api

#### Scenario: Inference goes to LiteLLM
- **WHEN** a client requests `POST https://<domain>/v1/responses`
- **THEN** it is answered by LiteLLM without passing through keyconnect-api

#### Scenario: Other v1 path refused
- **WHEN** a client requests `GET https://<domain>/v1/model/info` or `POST https://<domain>/v1/files`
- **THEN** the edge answers HTTP 404 and the request does not reach LiteLLM

#### Scenario: Internal path refused
- **WHEN** a client requests `POST https://<domain>/internal/authz`
- **THEN** the edge answers HTTP 404 and the request does not reach keyconnect-api

#### Scenario: Segment-exact API matcher
- **WHEN** a signed-in user requests `https://<domain>/api-access`
- **THEN** keyconnect-api answers with the web client's API access page, not an `/api/*` API response

#### Scenario: Metrics pages go to keyconnect-api
- **WHEN** a signed-in user requests `https://<domain>/metrics/cost`
- **THEN** keyconnect-api answers with the web client

### Requirement: Two hosts with TLS
The edge SHALL serve two hosts over TLS:
- `<domain>`: web client, `/api`, `/auth`, `/v1`.
- The LiteLLM admin host (see litellm-admin).

The LiteLLM admin hostname is a setting, with default `gateway.<domain>`. Certificates SHALL come from the source the setup chooses:
- automatic ACME;
- operator-supplied files;
- an internal CA;
- a front proxy that terminates TLS.

On `<domain>` the path `/auth/admin` MUST be blocked.

#### Scenario: Keycloak admin console only on its host
- **WHEN** a client requests `https://<domain>/auth/admin/master/console/`
- **THEN** the edge answers HTTP 404 and the request does not reach Keycloak

#### Scenario: Doubled slash does not bypass the block
- **WHEN** a client requests `https://<domain>/auth//admin/master/console/`
- **THEN** the edge answers HTTP 404 and the request does not reach Keycloak

#### Scenario: Certificates for every host
- **WHEN** the `single-host` example starts with domain `keyconnect.example.com`
- **THEN** `keyconnect.example.com` and `gateway.keyconnect.example.com` are served over valid TLS and no certificate is requested for `kcadmin.keyconnect.example.com`

#### Scenario: TLS at the operator's proxy
- **WHEN** the setup's front proxy terminates TLS for both hosts and forwards plain HTTP to the KeyConnect edge
- **THEN** both hosts are served over the operator's certificates and the KeyConnect edge requests no certificate

### Requirement: Keycloak hostname topology
Keycloak SHALL run with:
- `KC_HTTP_RELATIVE_PATH=/auth`;
- the public URL's host as its hostname;
- no public admin hostname (`KC_HOSTNAME_ADMIN` unset; the admin console is reached only on the internal network).

The edge SHALL clean each request path before matching routes (collapse `//` or refuse it with 404; refuse `.`/`..` segments with 404) and MUST block `/auth/admin` on `<domain>`. Encoded slashes (`%2F`) MUST be rejected everywhere except inside `/v1/models/{id}`, where `%2F` is decoded to `/`.

#### Scenario: Keycloak URLs
- **WHEN** the stack runs with domain `keyconnect.example.com` and realm `keyconnect`
- **THEN** the issuer is `https://keyconnect.example.com/auth/realms/keyconnect` and no public URL serves the admin console

#### Scenario: Custom admin hostname
- **WHEN** an operator sets an old Keycloak admin hostname setting
- **THEN** preflight warns that the setting is no longer used and starts without it

#### Scenario: Dot segments do not bypass the block
- **WHEN** a client requests `https://<domain>/auth/realms/../admin/master/console/`
- **THEN** the edge answers HTTP 404 and the request does not reach Keycloak

#### Scenario: Encoded slash does not bypass the block
- **WHEN** a client requests `https://<domain>/auth%2Fadmin/master/console/`
- **THEN** the edge refuses the request and it does not reach Keycloak

#### Scenario: Encoded slash in a model id
- **WHEN** a client requests `GET https://<domain>/v1/models/anthropic%2Fclaude-sonnet-4-5`
- **THEN** keyconnect-api answers for the model id `anthropic/claude-sonnet-4-5`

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

### Requirement: Admin gate session and seats
The gate session SHALL last at most 8 hours, and `/internal/authz` MUST re-check KeyConnect's `keyconnect-admin` role, the user's status and the session on every request. The gate MUST refuse `gateway.<domain>` to admins beyond the first 5 by admin grant time with "LiteLLM admin seats are full", so LiteLLM never creates a 6th user.

#### Scenario: Role removed mid-session
- **WHEN** an admin's `keyconnect-admin` role is removed in the plugin while their gate session is 1 hour old
- **THEN** their next request to `gateway.<domain>` is refused with HTTP 403

#### Scenario: Sixth admin
- **WHEN** a sixth user is granted `keyconnect-admin` and opens `https://gateway.<domain>/ui`
- **THEN** the gate refuses with "LiteLLM admin seats are full" and LiteLLM has still 5 users

#### Scenario: Gate session expires
- **WHEN** an admin's gate session is 8 hours old
- **THEN** the next request to `gateway.<domain>` signs in again through Keycloak

### Requirement: Freed admin seat
When one of the first 5 admins loses `keyconnect-admin`, the gate SHALL admit the next admin by grant time only after KeyConnect confirms that the old admin's LiteLLM user is deleted.

#### Scenario: Seat freed
- **WHEN** admin 2 of 6 loses `keyconnect-admin` and KeyConnect has not yet deleted their LiteLLM user
- **THEN** admin 6 is still refused with "LiteLLM admin seats are full" and is admitted after the deletion is confirmed, with LiteLLM never holding more than 5 users

## ADDED Requirements

### Requirement: Realm allows sign-up with verified email
The shipped realm SHALL allow self-registration with email verification and SHALL define no KeyConnect roles, no group
attributes and no `kc-sync` client. The `kc-sessions` service account SHALL hold only `manage-users`, `view-users`
and `view-events` (the admin sign-in failure alert reads stored `LOGIN_ERROR` events).

#### Scenario: Fresh realm
- **WHEN** a fresh stack imports the realm export
- **THEN** registration and email verification are on, no `keyconnect-admin` or `keyconnect-group-admin` role exists, and no `kc-sync` client exists

#### Scenario: Upgraded realm
- **WHEN** `realm-sync` applies the new realm file to a 0.4.0 realm after the one-time import
- **THEN** the old roles and `kc-sync` are gone and every user and credential is unchanged

## REMOVED Requirements

### Requirement: Keycloak event listener in the image
**Reason**: KeyConnect reads no group or role changes from Keycloak.
**Migration**: The `keycloak` image ships only the login theme; the SPI build step is removed.

### Requirement: Admin role in the realm export
**Reason**: Roles are KeyConnect records (membership).
**Migration**: The one-time import copies existing role holders; `realm-sync` removes the old roles afterwards.
