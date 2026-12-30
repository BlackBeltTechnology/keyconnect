# Spec Delta


## RENAMED Requirements

- FROM: `### Requirement: Second factor for admin hosts`
- TO: `### Requirement: Admins confirm a second check once per period`

## MODIFIED Requirements

### Requirement: Every route belongs to exactly one route class
Each route SHALL belong to exactly one of these classes:
- OIDC login `/api/web/auth/*` (login transaction cookie);
- browser `/api/web/*` other paths;
- desktop `/api/app/*`;
- model `/v1/*`;
- public (incl. static web client assets, and the tool sign-in `/api/device/start` and `/api/device/poll`, rate-limited per address);
- logout token `/api/keycloak/backchannel-logout`;
- internal `/internal/*`;
- signed-URL downloads `/downloads/*`;
- plugin `/kc-plugin/api/*`, on the LiteLLM admin host only (admin-host gate session and plugin session, see admin-plugin).

API requests without valid credentials for their class SHALL get 401. `/api/events` SHALL NOT exist. The edge's path matchers SHALL be segment-exact (`/api/*`), whatever proxy implements the edge.

#### Scenario: Web page path is not an API route
- **WHEN** a signed-in browser opens `/api-access`
- **THEN** the web client API access page is served and no `/api/*` route rule applies

#### Scenario: Session cookie on a desktop route
- **WHEN** a browser calls `GET /api/app/accounts` with only a session cookie
- **THEN** the response is 401

#### Scenario: Sign-in callback without a session
- **WHEN** Keycloak redirects a browser that has only the `__Host-kc-login` cookie to `/api/web/auth/callback`
- **THEN** the callback is handled in the OIDC login class and no session cookie or CSRF token is required

#### Scenario: Tool sign-in without a session
- **WHEN** pi calls `POST /api/device/start` with no credentials
- **THEN** the call is handled in the public class, and approving the code needs the browser class's session and CSRF token

#### Scenario: Old event path
- **WHEN** a client calls `GET /api/events`
- **THEN** the response is 404

#### Scenario: Session cookie on a plugin route
- **WHEN** a browser calls `GET https://<domain>/kc-plugin/api/accounts` with only a web session cookie
- **THEN** the edge answers 404, because plugin routes exist only on the LiteLLM admin host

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

### Requirement: Passkeys are the main sign-in
Keycloak's own passkeys (passwordless WebAuthn policy with passkeys on) SHALL be offered on the sign-in page: autofill
in the email field and a "Use a passkey" button. Passkeys SHALL require user verification and a discoverable credential,
with the relying party ID set to the configured domain. Passkeys stored on the device or in a password manager (iCloud
Keychain, Google Password Manager, 1Password, KeePassXC and the like, read from the OS passkey system, not a photo of a
QR code) SHALL work. One check SHALL sign anyone in: a passkey or a password, never both. A passkey sign-in SHALL NOT
ask for a password or code. Members SHALL never be asked for a second check or a one-time code; only admins have one
(see "Admins confirm a second check once per period").

#### Scenario: Sign in with a passkey
- **WHEN** a user with a passkey picks it from the email field's autofill or clicks "Use a passkey"
- **THEN** Keycloak signs the user in without a password or code

#### Scenario: Passkey in a password manager
- **WHEN** a user whose passkey is stored in KeePassXC or 1Password signs in
- **THEN** the password manager offers the passkey and the user is signed in without a QR code

#### Scenario: Desktop app sign-in with a passkey
- **WHEN** a user signs in to the desktop app and picks a passkey in the system browser
- **THEN** the app receives the result on its loopback redirect with no app change

#### Scenario: No code for members
- **WHEN** a member signs in, by passkey or by password
- **THEN** Keycloak never asks for a 6-digit code or shows an authenticator app QR code

### Requirement: Passkey offered after a password sign-in
After a fresh password sign-in in the web client, KeyConnect SHALL offer to add a passkey ("Add a passkey") at most
once every 30 days until the user has one; "Not now" SHALL continue the sign-in. The 30 days SHALL count per person, in every browser, from when the offer was shown. The offer SHALL also
appear right after a sign-up, without asking for the new password again (easy-first-sign-in D4). The offer SHALL NOT appear on a silent sign-in through an existing Keycloak session, nor to a user with a passkey or an authenticator app (Keycloak asks for the code before adding
a credential to such a user, which would put a code in the web client). The web client's account menu SHALL offer "Add a passkey" at any time; Keycloak
asks for the sign-in again first when it is older than 5 minutes. Registration SHALL prefer this device or the browser's
password manager, so the user does not need a phone.

#### Scenario: Passkey offer skipped
- **WHEN** a user without a passkey signs in with email and password and clicks "Not now" on "Add a passkey"
- **THEN** the web client opens signed in, and password sign-ins in the next 30 days show no offer

#### Scenario: Offer right after the sign-up
- **WHEN** a new person creates their account on Keycloak's page
- **THEN** "Add a passkey" shows next, without asking for the new password again

#### Scenario: No offer for an admin with an authenticator app
- **WHEN** a realm admin with an authenticator app signs in to the web client with a password
- **THEN** the web client opens without a passkey offer and without a code; "Add a passkey" stays in the account menu

#### Scenario: Passkey added after a password sign-in
- **WHEN** a user clicks "Add a passkey" after a password sign-in and the device confirms
- **THEN** the passkey is stored in Keycloak and the web client opens signed in

### Requirement: Admins confirm a second check once per period
Only realm admins SHALL have a second check, and only on the LiteLLM admin host: an authenticator-app code (TOTP) or a
passkey. Group admins work in the web client like members and have none. KeyConnect SHALL record the time of each
admin's last second check and SHALL ask for it at most once per `KEYCONNECT_ADMIN_CHECK_DAYS` (deploy setting, default
30, 1..90), across sessions and browsers: the gate requests level 2 (`acr_values`) only when the recorded check is
older than the period, else level 1. A browser the admin host has not seen before SHALL be asked for level 1 first
and, when the record is due, sent to Keycloak once more for level 2 within the same Keycloak session. Sign-in clients
SHALL default to level 1, so no other sign-in runs level 2. A passkey sign-in SHALL count as the check. Setting up an
authenticator app SHALL ask for one code once. The authenticator entry SHALL name the install ("KeyConnect
(<domain>)"), so several installs sit side by side in one app. KeyConnect sends no
reset mail: an admin who lost their password, passkeys or authenticator SHALL get a temporary password from the operator
(`jobs admin-password`, with `--lost-second-check` to remove the old checks) and set up a new one.

#### Scenario: Two-step verification
- **WHEN** an admin opens `https://gateway.<domain>/` and signs in with a passkey
- **THEN** the admin site opens with no password and no 6-digit code

#### Scenario: OTP asked once
- **WHEN** an admin signed in with a password and entered a code 10 days ago, and signs in with a password again
- **THEN** Keycloak asks for no code and the admin site opens
- **AND** after 30 days the next admin sign-in asks for one code

#### Scenario: Admin without a second factor
- **WHEN** an admin without a second check signs in with a password at `https://gateway.<domain>/` and sets up an authenticator app
- **THEN** the app shows the entry "KeyConnect (<domain>)", Keycloak asks for one code, and the admin site opens without asking again

#### Scenario: Stale admin authentication
- **WHEN** an admin whose last authentication is 13 hours old opens the LiteLLM admin site and their last second check is 5 days old
- **THEN** Keycloak asks for the sign-in again (one passkey or password) but no code before the admin site opens

#### Scenario: New browser within the period
- **WHEN** an admin entered a code 10 days ago and signs in with a password in another browser
- **THEN** the gate requests no second check and the admin site opens

#### Scenario: Passkey admin in a new browser
- **WHEN** an admin whose second check is due signs in with a passkey in a browser the admin host has not seen
- **THEN** Keycloak may ask for the passkey once more, never for a password or a code, and the admin site opens

#### Scenario: Group admin has no second check
- **WHEN** group admin Ana signs in to the web client with a password
- **THEN** she is asked for no code and her group admin pages open

#### Scenario: Two installs in one authenticator
- **WHEN** an admin of `kc.example.com` and `kc.other.org` sets up both
- **THEN** the authenticator lists "KeyConnect (kc.example.com)" and "KeyConnect (kc.other.org)" side by side

#### Scenario: Lost second check
- **WHEN** an admin whose laptop and phone were stolen gets a temporary password from the operator's `jobs admin-password --lost-second-check` and signs in on a new laptop
- **THEN** Keycloak asks them to set up a passkey or an authenticator app, the admin site opens after that, and the audit log records the operator's command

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

## ADDED Requirements

### Requirement: Passkey on this device after a phone sign-in
When a user signs in with a passkey from another device (the browser's QR code), the web client SHALL offer "Add a
passkey on this computer" once, so the next sign-in needs no phone.

#### Scenario: QR only once
- **WHEN** a user signs in on a new laptop by scanning the QR code with their phone and accepts "Add a passkey on this computer"
- **THEN** their next sign-in on that laptop uses Touch ID or the laptop's PIN and shows no QR code

### Requirement: Group-admin writes are rate-limited
Group-admin writes SHALL be limited per group admin, with operator-configurable defaults of 20 new invite links per hour and 60 other group-admin writes per hour. A request over the limit SHALL get 429 with `Retry-After` and no effect.

#### Scenario: Too many invites
- **WHEN** group admin Kenji creates 20 invite links within an hour and then a 21st
- **THEN** the 21st gets 429 with `Retry-After` and no link is created

### Requirement: Invite link routes
`GET /join/<token>` SHALL be a public web client page and `/api/web/invite-links/*` browser routes with session and
CSRF, except the anonymous link lookup. Both SHALL be rate-limited per IP (default 30 per minute) and per user, answer
every invalid link state with the same 404, send `Referrer-Policy: no-referrer`, and never log the token.

#### Scenario: Token guessing
- **WHEN** one IP opens 31 different `/join/<token>` URLs within a minute
- **THEN** the 31st gets 429 with `Retry-After`

#### Scenario: Accept without CSRF token
- **WHEN** a cross-site form posts to `/api/web/invite-links/<token>/accept` with the victim's session cookie
- **THEN** the request is refused with 403 and nobody joins

### Requirement: CodeQL runs in CI
CI SHALL run GitHub CodeQL with the `security-and-quality` suites for Python and JavaScript on every pull request and on
main, and a new high or critical alert SHALL fail the pull request.

#### Scenario: New XSS sink
- **WHEN** a pull request renders a server value with `innerHTML` without escaping
- **THEN** the CodeQL check reports it and the pull request cannot merge
