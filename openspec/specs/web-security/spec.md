# web-security Specification

## Purpose
Defines how the KeyConnect web client, desktop app, server API and admin sites are protected: route classes, the auth gate for admin hosts (keyconnect-api `/internal/authz`, enforced by whatever edge implements the edge route contract), Keycloak sign-in with PKCE, server-held sessions and realm values, second factor and step-up for admin hosts, break-glass access, the desktop sign-in and "Open in app" hand-off, per-request authorization, browser hardening, outbound fetch limits, log hygiene, rate limits, audit and operator alerts.

## Requirements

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

### Requirement: Browser routes use a session cookie and CSRF token
Routes under `/api/web/*` SHALL authenticate with a `__Host-` session cookie, and every state-changing request on them SHALL also carry a valid CSRF token. CORS SHALL allow only the site's own origin.

#### Scenario: Missing CSRF token
- **WHEN** a POST to `/api/web/keys` arrives with a session cookie and without a valid CSRF token
- **THEN** it is rejected with 403 and no key is created

#### Scenario: Foreign origin
- **WHEN** a page on another origin calls the KeyConnect API from the browser
- **THEN** the response grants no cross-origin access

### Requirement: Desktop routes use a desktop bearer token
Routes under `/api/app/*` SHALL authenticate with a Keycloak bearer access token whose `azp` is the desktop client, with no CSRF token. A token issued to any other client SHALL get 401.

#### Scenario: Desktop bearer token without CSRF
- **WHEN** the desktop app calls `POST /api/app/asks` with a valid desktop bearer token and no CSRF token
- **THEN** the request is accepted

#### Scenario: Token of another client
- **WHEN** a bearer token issued to client `kc-gate` is sent to `GET /api/app/accounts`
- **THEN** the response is 401

### Requirement: Model routes use an API key and bypass keyconnect-api
`/v1/*` routes SHALL authenticate with an API key, checked by LiteLLM, or by keyconnect-api through LiteLLM for its routes.
- **To LiteLLM:** the edge SHALL forward only the three allowlisted POST `/v1` inference paths, without the admin auth gate.
- **To keyconnect-api:** `POST /v1/messages/count_tokens`, `GET /v1/models` and `GET /v1/models/{id}`.
- **Everything else:** every other `/v1` path or method SHALL get 404 (see gateway-runtime for the allowlist).

#### Scenario: Inference does not pass through keyconnect-api
- **WHEN** a client sends `POST /v1/responses` with a valid API key
- **THEN** the edge forwards it to LiteLLM and keyconnect-api receives no call for it

#### Scenario: Model list goes to keyconnect-api
- **WHEN** a client sends `GET /v1/models` with a valid API key
- **THEN** keyconnect-api answers it

#### Scenario: Unlisted model path
- **WHEN** a client sends `POST /v1/files` with a valid API key
- **THEN** the edge answers 404 and LiteLLM receives no call

### Requirement: Encoded slashes are accepted only in model ids
The edge SHALL accept `%2F` only inside `/v1/models/{id}`, decoding it to `/`. On every other path a request with an encoded slash SHALL be rejected before routing.

#### Scenario: Encoded model id
- **WHEN** a client sends `GET /v1/models/anthropic%2Fclaude-sonnet-4-5` with a valid API key
- **THEN** keyconnect-api answers for model `anthropic/claude-sonnet-4-5`

#### Scenario: Encoded slash elsewhere
- **WHEN** a client requests `/api/web/accounts%2Fx`
- **THEN** the edge rejects the request with 400 and keyconnect-api receives no call

### Requirement: Only listed routes are public
Only `/healthz`, `/api/public/config`, the app update manifest, the update files under `/updates/<version>/` and the static web client assets (which hold no data) SHALL be served without authentication. `/api/public/config` SHALL return the issuer, client ids, `minAppVersion`, API version and feature flags. Every other web page and KeyConnect API route SHALL require a session: an unauthenticated API request gets 401 and an unauthenticated page request is redirected to the Keycloak login.

#### Scenario: Anonymous page request
- **WHEN** a browser without a session opens `/metrics`
- **THEN** it is redirected to the Keycloak login under `/auth`

#### Scenario: Anonymous API request
- **WHEN** a client without a session calls `GET /api/web/accounts`
- **THEN** the response is 401 and contains no data

#### Scenario: Public config before sign-in
- **WHEN** a desktop app with no token calls `GET /api/public/config`
- **THEN** the response carries the issuer URL, the desktop client id, `minAppVersion`, the API version and the feature flags

### Requirement: Update files are public and signed
The update files SHALL be public at `/updates/<version>/`: macOS `.app.tar.gz` (arm64, x64), Windows NSIS Setup.exe (x64, ARM64) and Linux AppImage (x86_64, arm64), each with its CI-made Tauri `.sig`; they are generic bytes, not secret. CI SHALL build no update manifest; keyconnect-api SHALL build it at runtime with its own URLs and each file's signature (see release-deployment).

#### Scenario: Update files listed
- **WHEN** release 0.9.0 is published
- **THEN** `/updates/0.9.0/` serves the macOS `.app.tar.gz`, the Windows Setup.exe and the AppImage, each beside its `.sig`, without authentication

#### Scenario: Public update manifest
- **WHEN** a client without credentials fetches the app update manifest from `https://keyconnect.example.com`
- **THEN** the manifest is returned, its file URLs point at `https://keyconnect.example.com` and each entry carries the file's signature

### Requirement: Installers need a session and a signed URL
Installers on the Desktop app page SHALL be served at `/downloads/<version>/` only to a signed-in user through signed URLs that live 5 minutes, checked by signature, expiry and a valid session. A URL past expiry, or opened without a session, SHALL be refused with 401 or 403.

#### Scenario: Expired installer link
- **WHEN** someone opens an installer download URL after its signature has expired
- **THEN** the download is refused

#### Scenario: Signed link opened without a session
- **WHEN** a valid, unexpired installer URL is opened in a browser with no session cookie
- **THEN** the download is refused with 401

### Requirement: Back-channel logout validates the logout token
`/api/keycloak/backchannel-logout` SHALL accept only a logout token signed by the realm with the expected issuer and audience and a non-empty `jti`, and SHALL then end the matching KeyConnect session. Each `jti` SHALL be accepted once: KeyConnect remembers it longer than the token's accepted `iat` window, and a replayed token is rejected with HTTP 400 and ends nothing.

#### Scenario: Forged logout token
- **WHEN** a request to `/api/keycloak/backchannel-logout` carries a logout token with an invalid signature
- **THEN** it is rejected and no session ends

#### Scenario: Replayed logout token
- **WHEN** a valid logout token that already ended a session is posted to `/api/keycloak/backchannel-logout` again
- **THEN** it is rejected with HTTP 400 and no session ends

### Requirement: Internal routes are unreachable from outside
Routes under `/internal/*` SHALL be reachable only on the deployment's internal network. The edge SHALL answer 404 for them on every host.

#### Scenario: Auth gate probed from the internet
- **WHEN** a client requests `https://<domain>/internal/authz`
- **THEN** the edge answers 404 and keyconnect-api receives no call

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

### Requirement: LiteLLM admin site signs in only through Keycloak SSO
After the gate, the LiteLLM admin site SHALL sign the admin in with its own SSO against the same Keycloak (client `litellm-admin`), silently because the Keycloak session exists. The gate SHALL block LiteLLM's UI password login, master-key login and virtual-key login.

#### Scenario: Silent LiteLLM sign-in
- **WHEN** an admin with a valid admin-host session opens `https://gateway.<domain>/ui`
- **THEN** LiteLLM signs the admin in through Keycloak without asking for a password again

#### Scenario: Virtual key sign-in refused
- **WHEN** someone tries to sign in to the LiteLLM admin site with a member's API key
- **THEN** the sign-in is refused

#### Scenario: Master key login blocked
- **WHEN** an admin submits the LiteLLM master key to the LiteLLM UI login on `gateway.<domain>`
- **THEN** the gate blocks the request and it never reaches LiteLLM

### Requirement: Break-glass and bootstrap access are documented
`docs/deploy.md` SHALL document two break-glass steps:
- creating the first admin with `kc.sh bootstrap-admin`;
- reaching the LiteLLM UI with the master key from inside the deployment's internal network, for example by `docker compose exec` or an SSH tunnel.

The LiteLLM UI SHALL NOT be published on any host port. Only the edge's entry points, as the setup publishes them, SHALL be reachable from outside.

#### Scenario: Gate down
- **WHEN** keyconnect-api is down and an operator follows the break-glass steps in `docs/deploy.md`
- **THEN** the operator reaches the LiteLLM UI through an SSH tunnel into the internal network

#### Scenario: Only web ports published
- **WHEN** the published ports of the running stack are listed
- **THEN** only the edge's ports are published and no LiteLLM port is among them

### Requirement: Sign-in happens only on Keycloak's themed login page
Sign-in SHALL be Keycloak's own login page with the KeyConnect theme, served under `/auth` on the same domain. KeyConnect code SHALL never receive passwords or OTP codes and SHALL NOT use the password grant. Keycloak's frame protection SHALL stay on. Brute-force detection, lockout and password policy SHALL be Keycloak's.

#### Scenario: Password goes only to Keycloak
- **WHEN** a user submits email and password on the sign-in page
- **THEN** the form posts to Keycloak under `/auth`
- **AND** no KeyConnect service receives the password

#### Scenario: Login page cannot be framed
- **WHEN** another site embeds the login page in an iframe
- **THEN** the browser refuses to render it

#### Scenario: Wrong password
- **WHEN** a user enters a password that does not match
- **THEN** the page shows "That email and password don't match. Check them and try again."

### Requirement: Login page shows only configured identity providers
The login theme SHALL show an identity-provider button only for each identity provider configured in the Keycloak realm.

#### Scenario: Only GitHub configured
- **WHEN** the realm has GitHub as its only identity provider
- **THEN** the login page shows "Continue with GitHub" and no Google button

#### Scenario: No identity providers
- **WHEN** the realm has no identity providers
- **THEN** the login page shows no identity-provider buttons

### Requirement: Keep me signed in is Keycloak remember-me
"Keep me signed in" SHALL be Keycloak remember-me, which only lengthens the Keycloak SSO session. It SHALL NOT change KeyConnect's session timeouts.

#### Scenario: Remember-me does not extend the KeyConnect session
- **WHEN** a user signs in with "Keep me signed in" checked
- **THEN** the KeyConnect session still has an idle timeout of 8 hours and an absolute timeout of 30 days

### Requirement: Web client uses Authorization Code with PKCE through a backend-for-frontend
The web client SHALL sign in with the OIDC Authorization Code flow with PKCE, run by the server as a backend-for-frontend. OIDC tokens SHALL stay on the server. The browser SHALL hold a `__Host-` session cookie marked HttpOnly, Secure and SameSite=Strict, plus during sign-in a `__Host-kc-login` cookie with SameSite=Lax and a 10-minute lifetime used only by the OIDC callback. No token SHALL appear in localStorage, sessionStorage or any URL.

#### Scenario: Browser holds only the session cookie
- **WHEN** a user completes sign-in
- **THEN** the browser has a `__Host-` cookie with HttpOnly, Secure and SameSite=Strict
- **AND** no access, refresh or ID token is present in browser storage or the address bar

#### Scenario: Login transaction cookie
- **WHEN** a user starts sign-in in the web client
- **THEN** the server sets a separate `__Host-kc-login` cookie with SameSite=Lax that expires after 10 minutes and is read only by the OIDC callback
- **AND** the session cookie set after the callback stays SameSite=Strict

#### Scenario: Missing PKCE rejected
- **WHEN** an authorization code is redeemed without the matching PKCE verifier
- **THEN** the token exchange fails and no session is created

#### Scenario: Two tabs sign in at once
- **WHEN** two tabs of one browser start sign-in and both finish on Keycloak's form, in either order
- **THEN** both callbacks create a session and neither tab is sent back to sign in again
- **AND** the same callback URL with another browser's `__Host-kc-login` cookie creates no session

### Requirement: Keycloak realm session values are fixed
The realm SHALL be deployed with access token lifetime 5 minutes, SSO session idle 8 hours, SSO session max 30 days, remember-me idle 30 days and max 30 days, offline session idle 90 days with no offline session max lifespan, and "Revoke refresh token" on realm-wide. The offline values apply to the desktop app, which refreshes its session at least daily while it runs (desktop-client "Sessions are kept alive in the background"), so its session ends only when the person signs out, a device is revoked, an admin suspends the person, or the app has not run for 90 days.

#### Scenario: Realm values applied
- **WHEN** a fresh stack starts
- **THEN** the realm reports access token lifetime 5 minutes, SSO idle 8 hours, SSO max 30 days, remember-me idle and max 30 days, offline idle 90 days, offline max lifespan off and "Revoke refresh token" on

#### Scenario: Existing realm gets the offline values
- **WHEN** realm-sync applies the realm file to a realm imported by an older release
- **THEN** the realm reports offline idle 90 days and offline max lifespan off, and existing offline sessions keep working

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

### Requirement: Refresh tokens rotate and refresh single-flight
Refresh tokens SHALL rotate with reuse detection (`revokeRefreshToken` on, `refreshTokenMaxReuse` 1): an old refresh token may be used once more, so a client that lost the answer to a refresh (network cut, sleep) or could not save the new token can retry with the token it still holds; any further use of it is refused with `invalid_grant`. The backend-for-frontend SHALL refresh single-flight per session through a Redis lock shared by all keyconnect-api replicas, with a 10 second lock TTL. A waiter SHALL re-read once after the lock frees or expires and, still without a fresh token, answer a retryable 503. The desktop app's Rust client single-flight per session, so parallel requests at token expiry cause one refresh.

#### Scenario: Lost refresh answer retried
- **WHEN** the desktop app refreshes, never receives the answer, and refreshes again with the same refresh token
- **THEN** the retry succeeds and the person stays signed in

#### Scenario: Old refresh token reused
- **WHEN** a refresh token that was already used twice is sent to Keycloak again
- **THEN** the refresh is rejected with `invalid_grant`

#### Scenario: Parallel requests at expiry
- **WHEN** 5 web requests of one session arrive at the same moment just after the access token expired
- **THEN** the backend-for-frontend sends one refresh to Keycloak and all 5 requests succeed

#### Scenario: Parallel requests on two replicas
- **WHEN** 2 requests of one session reach 2 different keyconnect-api replicas just after the access token expired
- **THEN** one refresh is sent to Keycloak, under the shared Redis lock, and both requests succeed

#### Scenario: Lock holder dies mid-refresh
- **WHEN** the replica holding the refresh lock is killed before it stores the new token
- **THEN** the lock expires after 10 seconds, the waiting request re-reads once, finds no fresh token and answers a retryable 503

### Requirement: Event stream re-checks the session
The desktop event stream at `/api/app/events` SHALL re-check the caller's session every 5 minutes and SHALL close on session revoke, group move or role change.

#### Scenario: Stream closed after a group move
- **WHEN** a user with an open event stream is moved to another group
- **THEN** the stream is closed within 5 minutes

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

### Requirement: Desktop app signs in as a public client in the system browser
The desktop app SHALL sign in as a public OIDC client with PKCE through the system browser and a loopback redirect, requesting `offline_access`. Its offline session SHALL be independent of the browser session. The app SHALL never see the user's password. The loopback listener SHALL bind both 127.0.0.1 and ::1 on the same port and accept only the expected path and `state`. The server SHALL accept `localhost`, `127.0.0.1` or `[::1]` as the redirect host.

#### Scenario: Sign-in opens the browser
- **WHEN** a user clicks Sign in in the desktop app
- **THEN** the company sign-in (Keycloak) opens in the system browser and the app shows "Finish in your browser"
- **AND** the app receives the result on a loopback redirect to 127.0.0.1

#### Scenario: Browser resolves localhost to IPv6
- **WHEN** the redirect goes to `http://localhost:<port>/callback` and the browser connects over ::1
- **THEN** the app's listener on ::1 receives it and sign-in completes

#### Scenario: Wrong state on the loopback
- **WHEN** the loopback listener receives a redirect whose `state` does not match the pending sign-in
- **THEN** the app ignores it and stays signed out

### Requirement: Desktop refresh tokens are kept in the OS keychain
The desktop app SHALL store its refresh token only in the OS keychain. On Linux without a secret service the app SHALL keep tokens in memory only, ask the user to sign in at each start and show a notice saying so.

#### Scenario: Token storage
- **WHEN** the desktop app has signed in
- **THEN** its refresh token is in the OS keychain and in no file of the app

#### Scenario: Linux without a secret service
- **WHEN** the app starts on Linux with no secret service available
- **THEN** it keeps tokens in memory only, writes none to disk and shows a notice that sign-in is needed at each start

### Requirement: Users can revoke signed-in devices
The web client's account menu SHALL list the user's desktop offline sessions by device label (the OS machine name the app sends at sign-in, editable) with a Revoke action that deletes that offline session. The app's access token SHALL stop working within its 5-minute lifetime.

#### Scenario: Device revoked
- **WHEN** a user clicks Revoke next to "MacBook Pro" in the signed-in devices list
- **THEN** that offline session is deleted and within 5 minutes the app's API calls get 401 and its event stream closes

### Requirement: Open in app carries no credential and names nobody
"Open in app" SHALL open `keyconnect://open?server=<server URL>&who=<code>` carrying only the server address and a short code of who is signed in on the website: the first 12 hex digits of SHA-256 over server address and random user id. It MUST NOT carry a token, sign-in code, name, email or user id, and the app SHALL use the code only to compare it with its own accounts. On first use for a server the app SHALL show the server host and ask the user to confirm, then run its own Keycloak PKCE sign-in in the system browser. The app SHALL accept `/api/public/config` only if its issuer is `https://<same host>/auth/...`, the same origin as the server address, and SHALL refuse the server otherwise.

#### Scenario: Link carries no credential
- **WHEN** a user clicks "Open in app" on `https://keyconnect.example.com`
- **THEN** the opened link is `keyconnect://open?server=https://keyconnect.example.com&who=<12 hex digits>` with no other parameter

#### Scenario: First use asks to confirm the server
- **WHEN** the app receives the link for a server it has never used
- **THEN** it shows "keyconnect.example.com" and asks the user to confirm before signing in

#### Scenario: Sign-in after confirming
- **WHEN** the user confirms and already has a Keycloak session in the browser
- **THEN** the app runs its PKCE sign-in in the system browser and is signed in without entering a password

#### Scenario: Issuer on another origin
- **WHEN** `https://keyconnect.example.com/api/public/config` names issuer `https://login.evil.example/auth/realms/keyconnect`
- **THEN** the app refuses the server and starts no sign-in

### Requirement: Desktop calls carry the app version
The app SHALL send `X-KeyConnect-App: <version>` on every `/api/app/*` call. The server SHALL answer 426 with update info to an `/api/app/*` call whose version is below `minAppVersion` or whose header is missing or malformed. Versions, including pre-releases, SHALL be ordered by semver (1.0.0-rc.1 is below 1.0.0). Update manifest and update file endpoints SHALL never answer 426, so an old app can still update.

#### Scenario: Old app blocked
- **WHEN** an app sends `X-KeyConnect-App: 0.9.0` to `GET /api/app/accounts` and `minAppVersion` is 1.0.0
- **THEN** the server answers 426

#### Scenario: Old app can still update
- **WHEN** the same 0.9.0 app fetches the update manifest
- **THEN** the manifest is returned with 200

#### Scenario: Missing or malformed version header
- **WHEN** a call to `GET /api/app/accounts` has no `X-KeyConnect-App` header, or the value `abc`
- **THEN** the server answers 426 with update info

#### Scenario: Pre-release below the minimum
- **WHEN** an app sends `X-KeyConnect-App: 1.0.0-rc.1` and `minAppVersion` is 1.0.0
- **THEN** the server answers 426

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

### Requirement: Browser hardening headers
Every response served by keyconnect-api SHALL carry a strict Content-Security-Policy with no inline script, `style-src 'self'` and `frame-ancestors 'none'`, HSTS without preload by default (preload is an operator option), `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. Keycloak SHALL keep its own headers for `/auth`.

#### Scenario: Headers present
- **WHEN** any web client page is fetched
- **THEN** the response has a CSP without `unsafe-inline` for scripts, with `style-src 'self'` and with `frame-ancestors 'none'`
- **AND** it has HSTS without `preload`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`

#### Scenario: Operator enables preload
- **WHEN** the operator sets the HSTS preload option
- **THEN** the HSTS header includes `preload`

#### Scenario: Theme bootstrap is an external file
- **WHEN** the web client page HTML is inspected
- **THEN** it contains no inline script and the theme bootstrap loads from an external file

#### Scenario: No inline styles
- **WHEN** any web client page is rendered
- **THEN** it uses no inline `style` attribute, the mockups' inline styles having become classes, and the browser reports no CSP violation

### Requirement: External fetches are SSRF-guarded
Every external provider and catalog fetch from keyconnect-api SHALL go only to hosts allowlisted in its source or provider definition, over HTTPS, to a resolved public address (not private, link-local, loopback or ULA), connecting to the validated IP, without following redirects, with a 30 second timeout and a size cap: 50,000,000 bytes for catalog and Artificial Analysis, 5,000,000 bytes for provider model-list, OAuth and usage responses. Over the cap, it SHALL abort and count as failed.

#### Scenario: Private address refused
- **WHEN** an allowlisted host name resolves to 10.0.0.5
- **THEN** keyconnect-api does not connect and logs the refusal

#### Scenario: DNS rebinding
- **WHEN** an allowlisted host resolves to 203.0.113.7 at validation and to 10.0.0.5 on a second lookup
- **THEN** keyconnect-api connects to 203.0.113.7 only

#### Scenario: Redirect not followed
- **WHEN** a catalog source answers with a 302 to another host
- **THEN** keyconnect-api does not follow it and treats the fetch as failed

#### Scenario: Plain HTTP refused
- **WHEN** a provider definition names an `http://` URL
- **THEN** keyconnect-api refuses the fetch

#### Scenario: Usage response over the cap
- **WHEN** a provider usage endpoint returns a 5,000,001-byte body
- **THEN** keyconnect-api aborts the fetch and counts it as failed

### Requirement: Internal calls use their own allowlist
Calls from keyconnect-api to LiteLLM, Keycloak, Redis and the operator alert webhook SHALL use a separate allowlist of internal services and the configured webhook URL, and SHALL NOT go to any other address.

#### Scenario: Internal service allowed
- **WHEN** keyconnect-api calls LiteLLM on the compose network
- **THEN** the call is allowed by the internal allowlist although LiteLLM has a private address

#### Scenario: Unlisted internal address refused
- **WHEN** code in keyconnect-api tries to call 10.0.0.9, which is on neither allowlist
- **THEN** the call is refused and logged

### Requirement: Client IP comes from the edge
Trusted proxies SHALL be one operator setting with default none. The edge and keyconnect-api both use it.
- **Edge:** SHALL remove any `X-Forwarded-For` from a peer outside the trusted ranges. It forwards either the client IP alone or the trusted chain with the trusted peer appended.
- **keyconnect-api:** SHALL read that header only from the edge or from a peer in the trusted ranges, taking the right-most address that is neither. It SHALL NOT trust a fixed hostname.

The client IP SHALL be used for logs and for rate limits on routes without a signed-in user.

#### Scenario: Spoofed forwarded header
- **WHEN** a client with the default setting sends `X-Forwarded-For: 1.2.3.4`
- **THEN** rate limits and logs use the client's actual remote address

#### Scenario: Operator sets a trusted proxy
- **WHEN** the operator sets trusted proxies to the load balancer's range and a request arrives through it
- **THEN** the client IP is taken from the forwarded header the load balancer set

#### Scenario: Operator's Traefik in front
- **WHEN** the operator's Traefik forwards to the KeyConnect edge and its range is in trusted proxies
- **THEN** two clients behind Traefik are rate-limited separately by their own addresses

### Requirement: Logs contain no content or secrets
No service log SHALL contain prompts, completions, OAuth or session tokens, API keys or the LiteLLM master key. The edge's access and error logs SHALL redact query strings and credential headers, whatever proxy implements the edge. LiteLLM SHALL run with `store_prompts_in_spend_logs: false` and no verbose body logging. A log-scrubbing test SHALL gate releases and run in `verify`.

#### Scenario: Log-scrubbing test
- **WHEN** the release test sends a request containing the marker prompt "kc-canary-7731" with a known API key and then searches all service logs
- **THEN** neither the marker, the completion, the API key nor the master key appears in any log

#### Scenario: Query string redacted
- **WHEN** a user downloads an installer through a signed URL
- **THEN** no edge log line contains the signature or other query values

#### Scenario: Spend logs hold no prompts
- **WHEN** a model request completes
- **THEN** the LiteLLM spend log row for it has no prompt or response content

### Requirement: Rate limits on sensitive endpoints
Sign-in, the KeyConnect API and the API key endpoints SHALL be rate-limited, per signed-in user on authenticated routes and per client IP otherwise. The limits SHALL be operator-configurable, with defaults of 10 sign-ins per minute per IP, 120 KeyConnect API calls per minute per user and 10 key creations per hour per user. A request over the limit SHALL get 429 with `Retry-After` and no effect until the window passes. Per-key model request limits are defined in identity.

#### Scenario: Too many key creations
- **WHEN** a user exceeds the rate limit on the API key endpoint
- **THEN** further requests get 429 until the limit window passes
- **AND** no keys are created by the rejected requests

#### Scenario: Shared office address
- **WHEN** two signed-in users behind the same office IP call the KeyConnect API and one exceeds the limit
- **THEN** only that user gets 429

#### Scenario: Default key creation limit
- **WHEN** a user with default limits creates 10 keys within an hour and then tries an 11th
- **THEN** the 11th request gets 429 with `Retry-After` and no key is created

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

### Requirement: LiteLLM-side edits are audited with the best known actor
An edit made in the LiteLLM admin site and found by reconcile SHALL be audited, best effort, with the actor taken from the `gateway.<domain>` auth gate access log when exactly one admin's requests match within 2 minutes of the edit, and otherwise (none or several candidate admins) with actor "unknown admin (LiteLLM admin site)".

#### Scenario: Actor matched
- **WHEN** reconcile finds a key edited in LiteLLM and the gate log shows only admin Ben made a request within 2 minutes of the edit
- **THEN** the audit record names Ben with source "LiteLLM admin site"

#### Scenario: Actor not matched
- **WHEN** reconcile finds an edit with no matching gate log entry within 2 minutes
- **THEN** the audit record names "unknown admin (LiteLLM admin site)"

#### Scenario: Several candidate admins
- **WHEN** reconcile finds an edit and the gate log shows admins Ben and Ana both made requests within 2 minutes of it
- **THEN** the audit record names "unknown admin (LiteLLM admin site)"

### Requirement: Operator alerts go to a configurable webhook
keyconnect-api SHALL send operator alerts to a configurable webhook for: backup failure, model catalog older than 6 hours, reconcile drift (see litellm-admin), refresh failures on more than 20% of accounts, and a burst of Keycloak `LOGIN_ERROR` events for client `kc-gate` (10 or more in a sliding 5-minute window). Each incident SHALL produce one alert and one "resolved" alert, with no repeats while the condition holds. A failed webhook POST SHALL be retried up to 3 times with backoff.

#### Scenario: Stale catalog alert
- **WHEN** the last successful catalog update is 6 hours and 1 minute old
- **THEN** one alert "Model catalog is stale" is posted to the webhook

#### Scenario: Refresh failure rate alert
- **WHEN** 3 of 10 connected accounts are in "refresh failing" state
- **THEN** an alert naming the 30% refresh failure rate is posted to the webhook

#### Scenario: Admin sign-in failure burst
- **WHEN** Keycloak records 10 `LOGIN_ERROR` events for client `kc-gate` within 5 minutes
- **THEN** an alert naming the admin host sign-in failures is posted to the webhook

#### Scenario: Below the burst threshold
- **WHEN** Keycloak records 9 `LOGIN_ERROR` events for client `kc-gate` within a sliding 5-minute window
- **THEN** no alert is posted

#### Scenario: Long outage alerts once
- **WHEN** the model catalog stays stale for 3 hours past the 6-hour mark and is then refreshed
- **THEN** exactly one "Model catalog is stale" alert and one "resolved" alert are posted

### Requirement: Being local is never trust
No route SHALL grant access, skip authentication or relax a check because a request appears to come from the local machine: neither the `Host` header (`localhost`, `127.0.0.1`, `[::1]`), nor `X-Forwarded-For`, `X-Real-IP` or `Forwarded` naming a loopback address, nor the TCP peer being a loopback or container address. Every route keeps the credential its route class requires ("Every route belongs to exactly one route class").

#### Scenario: Host header says localhost
- **WHEN** a client without a key sends `POST /v1/chat/completions` with `Host: localhost`
- **THEN** the request is refused with 401 and nothing is forwarded to a provider

#### Scenario: Forwarded header says loopback
- **WHEN** a client without a desktop token sends `GET /api/app/me` with `X-Forwarded-For: 127.0.0.1` and `X-Real-IP: 127.0.0.1`
- **THEN** the request is refused with 401

#### Scenario: Admin host from loopback
- **WHEN** a request without an admin session reaches the LiteLLM admin host with `X-Forwarded-Host: localhost` and `X-Forwarded-For: 127.0.0.1`
- **THEN** it gets the same answer as the same request without these headers, and reaches no admin page

### Requirement: Offline sessions survive upgrades and restarts
A Keycloak restart, a Keycloak image upgrade, a realm-sync run and `deploy.sh upgrade` MUST NOT end desktop offline sessions. realm-sync SHALL never delete clients, keys or components. A restore of a Keycloak database backup returns sessions to the backup's state; the deploy guide SHALL say that apps which refreshed after the backup must sign in again while "Revoke refresh token" is on.

#### Scenario: Keycloak restart
- **WHEN** a desktop app signed in, then Keycloak restarts
- **THEN** the app's next refresh succeeds and its next `/api/app/me` call answers 200

#### Scenario: Upgrade
- **WHEN** a desktop app signed in, then the operator runs `deploy.sh upgrade`
- **THEN** the app's offline session still exists in Keycloak, its next refresh succeeds and `/api/app/me` answers 200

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

### Requirement: Passkey offer after sign-up
After signing up on Keycloak's page a person SHALL be offered a passkey without typing the new password again; "Not now" SHALL
continue to where they were going. The page SHALL ask for no passkey name (browser, system and time make one) and SHALL NOT show
"Sign out from other devices". A sign-up SHALL count as one check (level 1), never as an admin's second check (level 2).

#### Scenario: Passkey added after sign-up
- **WHEN** a new person opens an invite link, signs up and clicks "Add a passkey"
- **THEN** they land signed in, in the group, without typing the new password again, and can sign in with only the passkey next time

#### Scenario: Existing install
- **WHEN** an install from before this change is updated
- **THEN** `realm-sync` gives its realm the new sign-up flow, and users, passwords and groups stay

#### Scenario: Sign-up is not a second check
- **WHEN** a sign-in that asks for level 2 goes through the sign-up page
- **THEN** Keycloak reports level 1 for it, and the admin site still asks for the second check

#### Scenario: Not now
- **WHEN** a new person clicks "Not now"
- **THEN** they land signed in on the page they came from

### Requirement: The website never becomes another person quietly
Keycloak keeps one session per browser. When a website session ended and Keycloak's session belongs to somebody else, the website MUST NOT
sign that person in silently: the sign-in page SHALL name them and offer a different account, and only a sign-in made there counts.

#### Scenario: Somebody signs in through the desktop app
- **WHEN** Ben is signed in on the website, Nora signs in through the desktop app in the same browser, and Ben goes on
- **THEN** the sign-in page shows Nora's account with "Enter your password to continue, or use a different account.", and Ben can sign in and lands where he was

### Requirement: An open page stays with its person
A page that was open for one person SHALL stop and say who is signed in now when the browser's session became another person's; nothing
done on it SHALL count as theirs. "Add a passkey" MUST check who Keycloak's session belongs to before the registration.

#### Scenario: Another tab signed in as somebody else
- **WHEN** a page still shows Ben and the browser's website session is Nora's now
- **THEN** a change made on that page is refused, and the next load shows "Nora Park is signed in now" with "Continue as Nora"

#### Scenario: Passkey for the wrong person
- **WHEN** Ben clicks "Add a passkey" while Keycloak's browser session is Nora's
- **THEN** no registration opens; the sign-in page asks first

### Requirement: Sign-in page shows its ways to sign in at once
The sign-in page SHALL show the password form and "Use a passkey" without scrolling at 860 x 790 and on phones from 375 x 667. Pages that
ask for a new password SHALL show the password rules before any error and mark the password fields as required.

#### Scenario: Small window
- **WHEN** the sign-in page opens in a window of 860 x 790
- **THEN** "Use a passkey" is visible without scrolling
