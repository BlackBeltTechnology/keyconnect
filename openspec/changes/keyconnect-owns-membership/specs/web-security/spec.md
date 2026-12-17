# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Authorization is checked on every request from the membership store`
- TO: `### Requirement: Authorization is checked on every request from KeyConnect's records`

## MODIFIED Requirements

### Requirement: Authorization is checked on every request from KeyConnect's records
Group isolation, the user's status, the admin role and the group admin role SHALL be checked on every API call by keyconnect-api, using the identity from the validated session, token or plugin claim and the group, roles and status from KeyConnect's membership records (membership), never token claims, Keycloak data or group, user or role values sent by the client.

#### Scenario: Member asks for all groups
- **WHEN** a member sends a usage request with scope "all"
- **THEN** the response is 403 and contains no data

#### Scenario: Member names another group
- **WHEN** a member of "platform" requests data with group "data" in the query
- **THEN** the request is refused with 403 and no "data" records are returned

#### Scenario: Role removed during a session
- **WHEN** an admin's `keyconnect-admin` role is removed in the plugin while their web session is open
- **THEN** their next usage request with scope "all" gets 403

#### Scenario: Member calls a group-admin route
- **WHEN** a member without `keyconnect-group-admin` calls `POST /api/web/group/invites`
- **THEN** the response is 403 and no invite is created

#### Scenario: Group admin names another group
- **WHEN** group admin Ana of "platform" sends a group-admin request whose body names group "data"
- **THEN** the request acts on "platform" from KeyConnect's records or is refused with 403, and nothing in "data" changes

#### Scenario: Suspended during a session
- **WHEN** a realm admin suspends Bob while his web session is open
- **THEN** Bob's next API request gets 403 "Your access is suspended" and his session is ended

### Requirement: Edge auth gate guards the admin hosts
The edge SHALL send every request on the LiteLLM admin host through an auth check against keyconnect-api `/internal/authz`, and apply it on no other host. It works like Caddy's `forward_auth`, whatever proxy implements the edge. The LiteLLM admin hostname is a setting, with default `gateway.<domain>`.

Hosts SHALL serve:
- `<domain>`: the web client, `/api`, `/auth` and `/v1`;
- the LiteLLM admin host: the LiteLLM admin site, and the KeyConnect plugin UI at `/kc-plugin/*` from keyconnect-api.

`/auth/admin` SHALL be blocked on `<domain>`, and Keycloak's admin console SHALL NOT be published. `/kc-plugin/*` SHALL be answered 404 by the edge on every host except the LiteLLM admin host.

#### Scenario: Keycloak admin console blocked on the main host
- **WHEN** anyone requests `https://<domain>/auth/admin/master/console`
- **THEN** the request is refused with 404 and never reaches Keycloak

#### Scenario: Admin console on its own host
- **WHEN** anyone opens `https://kcadmin.<domain>/`
- **THEN** no KeyConnect host serves it; admins manage people and groups in the plugin (membership)

#### Scenario: Gate on any edge
- **WHEN** the edge is the operator's Traefik and a browser without an admin session opens the LiteLLM admin host
- **THEN** keyconnect-api `/internal/authz` refuses and LiteLLM receives nothing

#### Scenario: Plugin UI behind the gate
- **WHEN** a browser without an admin session requests `https://gateway.<domain>/kc-plugin/`
- **THEN** the gate refuses it and keyconnect-api serves nothing

#### Scenario: Plugin only on the LiteLLM admin host
- **WHEN** anyone requests `https://<domain>/kc-plugin/`
- **THEN** the edge answers 404

### Requirement: Admin hosts use their own admin session
`gateway.<domain>` SHALL use its own host-scoped session from OIDC client `kc-gate`, issued only
to a user with KeyConnect's `keyconnect-admin` role who is not suspended, a second check within the period (`acr` 2 in this sign-in, or a
second check KeyConnect recorded less than `KEYCONNECT_ADMIN_CHECK_DAYS` ago; "Admins confirm a second check once per period") and an
authentication within 12 hours (`max_age`), and living 8 hours. `/internal/authz` SHALL re-check the role, status and session
against KeyConnect's records on every request. A member session or `<domain>` cookie SHALL NOT open the admin host.

#### Scenario: Member opens the gateway host
- **WHEN** a signed-in member without the `keyconnect-admin` role opens `https://gateway.<domain>/`
- **THEN** access is refused with 403

#### Scenario: Main-host cookie not accepted
- **WHEN** an admin with only a `<domain>` session cookie opens `https://gateway.<domain>/`
- **THEN** the admin is sent through the admin-host sign-in first

#### Scenario: Role removed during an admin-host session
- **WHEN** an admin with a 1-hour-old admin-host session loses the `keyconnect-admin` role in the plugin
- **THEN** the admin's next request to `gateway.<domain>` is refused with 403

#### Scenario: Admin-host session expires
- **WHEN** an admin-host session reaches 8 hours of age
- **THEN** the next request to `gateway.<domain>` goes through the admin-host sign-in again

#### Scenario: Sign-in without a second factor
- **WHEN** an admin whose last second check is 31 days old signs in to the admin host with a password and the token's `acr` is "1"
- **THEN** the gate refuses the admin-host session and Keycloak asks for one code or a passkey

#### Scenario: Remembered device without a fresh second factor
- **WHEN** an admin signs in to the admin host on a remembered device, the token carries `acr="1"` and the last second check is older than `KEYCONNECT_ADMIN_CHECK_DAYS`
- **THEN** the gate refuses the admin-host session and asks for one code or a passkey

### Requirement: Sessions are short-lived and end with Keycloak
KeyConnect web sessions SHALL have an idle timeout of 8 hours and an absolute timeout of 30 days. Sign-out SHALL end the Keycloak browser session (RP-initiated logout), and a Keycloak back-channel logout SHALL end the matching KeyConnect session. Suspending a user in KeyConnect SHALL end their KeyConnect web sessions and their desktop offline sessions. Web sign-out SHALL NOT end the desktop app's offline session.

#### Scenario: Sign out ends the Keycloak session
- **WHEN** a user clicks Sign out in the web client
- **THEN** the KeyConnect session cookie is cleared and the Keycloak session ends
- **AND** opening `/metrics` again leads to the Keycloak login

#### Scenario: Web sign-out keeps the desktop app signed in
- **WHEN** a user signed in to both the web client and the desktop app signs out in the web client
- **THEN** the desktop app's next API call still succeeds

#### Scenario: Admin ends a session in Keycloak
- **WHEN** a realm admin suspends a user in the plugin
- **THEN** that user's next KeyConnect web request gets 401 or a redirect to the login, and their desktop app is signed out within 5 minutes

#### Scenario: Idle timeout
- **WHEN** a session has been idle for 8 hours and 1 minute
- **THEN** the next request is treated as unauthenticated

#### Scenario: Absolute timeout
- **WHEN** a session in constant use reaches 30 days since sign-in
- **THEN** the next request is treated as unauthenticated

### Requirement: Audit events are append-only and kept for one year
Every key action, gift change, reconcile correction and membership, role, group, rule and suspension change SHALL be written to an append-only `audit_events` table in the KeyConnect database with who, what, before, after and source. Records SHALL be kept for 1 year and included in backups. Purging SHALL run under a separate database role, and DELETE of rows younger than 1 year SHALL be rejected.

#### Scenario: Key revocation is audited
- **WHEN** a user revokes an API key
- **THEN** `audit_events` records the user, the revocation, the key's prior status, its new status and source "web"

#### Scenario: Gift is audited
- **WHEN** an owner answers an ask with "Yes, give 10%"
- **THEN** `audit_events` records the owner, the grant, and the gift before and after

#### Scenario: Audit rows cannot be changed
- **WHEN** the keyconnect-api database role attempts an UPDATE on `audit_events`
- **THEN** the database rejects it

#### Scenario: Young audit rows cannot be deleted
- **WHEN** the purge role attempts to DELETE an `audit_events` row that is 200 days old
- **THEN** the database rejects it
