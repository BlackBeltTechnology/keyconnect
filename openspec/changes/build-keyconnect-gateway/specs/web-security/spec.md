# web-security Specification

## Purpose
Defines how the KeyConnect web client, desktop app and server API are protected: Keycloak sign-in with PKCE, server-held sessions, second factor and step-up, the one-time app hand-off, per-request authorization, browser hardening, rate limits and audit.

## ADDED Requirements

### Requirement: Nothing in the web client is public
Every web page, every KeyConnect API route, the metrics tool and the installer downloads SHALL require a valid session. An unauthenticated API request SHALL get 401 and an unauthenticated page request SHALL be redirected to the Keycloak login. Installers SHALL be served only through short-lived signed URLs.

#### Scenario: Anonymous page request
- **WHEN** a browser without a session opens `/metrics`
- **THEN** it is redirected to the Keycloak login under `/auth`

#### Scenario: Anonymous API request
- **WHEN** a client without a session calls a KeyConnect API route under `/api`
- **THEN** the response is 401 and contains no data

#### Scenario: Expired installer link
- **WHEN** someone opens an installer download URL after its signature has expired
- **THEN** the download is refused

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

### Requirement: Web client uses Authorization Code with PKCE through a backend-for-frontend
The web client SHALL sign in with the OIDC Authorization Code flow with PKCE, run by the server as a backend-for-frontend. OIDC tokens SHALL stay on the server. The browser SHALL hold only a `__Host-` session cookie marked HttpOnly, Secure and SameSite=Strict. No token SHALL appear in localStorage, sessionStorage or any URL.

#### Scenario: Browser holds only the session cookie
- **WHEN** a user completes sign-in
- **THEN** the browser has a `__Host-` cookie with HttpOnly, Secure and SameSite=Strict
- **AND** no access, refresh or ID token is present in browser storage or the address bar

#### Scenario: Missing PKCE rejected
- **WHEN** an authorization code is redeemed without the matching PKCE verifier
- **THEN** the token exchange fails and no session is created

### Requirement: Sessions are short-lived and end with Keycloak
Access tokens SHALL be short-lived and refresh tokens SHALL rotate on use. Sessions SHALL have an idle timeout and an absolute timeout. Sign-out SHALL end the Keycloak session (RP-initiated logout), and a Keycloak back-channel logout SHALL end the matching KeyConnect session.

#### Scenario: Sign out ends the Keycloak session
- **WHEN** a user clicks Sign out in the web client
- **THEN** the KeyConnect session cookie is cleared and the Keycloak session ends
- **AND** opening `/metrics` again leads to the Keycloak login

#### Scenario: Admin ends a session in Keycloak
- **WHEN** an admin logs a user out from the Keycloak admin console
- **THEN** that user's next KeyConnect request gets 401 or a redirect to the login

#### Scenario: Idle timeout
- **WHEN** a session has been idle longer than the configured idle timeout
- **THEN** the next request is treated as unauthenticated

### Requirement: Second factor and step-up for admin sign-in
MFA with WebAuthn or TOTP SHALL be configurable in Keycloak and shown on the themed login page. KeyConnect has no admin actions (see `litellm-admin`); the Keycloak client of the LiteLLM admin site SHALL require a second factor and a recent authentication (`max_age`), so an admin session never rides on an old member login.

#### Scenario: Two-step verification
- **WHEN** a user with TOTP enabled enters a correct password
- **THEN** the login page asks for the 6-digit verification code before signing in

#### Scenario: Stale admin authentication
- **WHEN** an admin whose last authentication is older than the step-up limit opens the LiteLLM admin site
- **THEN** Keycloak asks for the password and second factor again before the admin site opens

### Requirement: Desktop app signs in as a public client in the system browser
The desktop app SHALL sign in as a public OIDC client with PKCE through the system browser and a loopback redirect. The app SHALL never see the user's password. Its refresh tokens SHALL be stored only in the OS keychain.

#### Scenario: Sign-in opens the browser
- **WHEN** a user clicks Sign in in the desktop app
- **THEN** the company sign-in (Keycloak) opens in the system browser and the app shows "Finish in your browser"
- **AND** the app receives the result on a loopback redirect

#### Scenario: Token storage
- **WHEN** the desktop app has signed in
- **THEN** its refresh token is in the OS keychain and in no file of the app

### Requirement: Open in app uses a single-use 60-second code
"Open in app" SHALL hand the desktop app a single-use code that expires after 60 seconds, is bound to the signed-in user and is exchanged over TLS. The `keyconnect://` link SHALL carry no token.

#### Scenario: Code redeemed in time
- **WHEN** a user clicks "Open in app" and the app redeems the code within 60 seconds
- **THEN** the app is signed in as that user

#### Scenario: Code reused
- **WHEN** a code that was already redeemed is sent again
- **THEN** the exchange is rejected and no session is issued

#### Scenario: Code expired
- **WHEN** the app redeems a code 61 seconds after it was issued
- **THEN** the exchange is rejected

### Requirement: Authorization is checked on every request from the token
Group isolation and the admin role SHALL be checked on every API call and every metrics query, using only the server-side token, never group, user or role values sent by the client. The metrics tool SHALL sit behind the same auth proxy with the caller's group as tenant filter.

#### Scenario: Member asks for all groups
- **WHEN** a member sends a usage request with scope "all"
- **THEN** the response contains only data of the member's own group

#### Scenario: Member names another group
- **WHEN** a member of "platform" requests data with group "data" in the query
- **THEN** the request is refused and no "data" records are returned

#### Scenario: Metrics query is tenant-filtered
- **WHEN** a member of "platform" opens the full metrics view
- **THEN** every panel shows only "platform" data

### Requirement: Browser hardening headers
Every web response SHALL carry a strict Content-Security-Policy with no inline script and `frame-ancestors 'none'`, HSTS with preload, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.

#### Scenario: Headers present
- **WHEN** any web client page is fetched
- **THEN** the response has a CSP without `unsafe-inline` for scripts and with `frame-ancestors 'none'`
- **AND** it has HSTS with preload, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`

### Requirement: CSRF and CORS protection
Every state-changing request SHALL require a valid CSRF token. CORS SHALL allow only the site's own origin.

#### Scenario: Missing CSRF token
- **WHEN** a POST that creates an API key arrives without a valid CSRF token
- **THEN** it is rejected with 403 and no key is created

#### Scenario: Foreign origin
- **WHEN** a page on another origin calls the KeyConnect API from the browser
- **THEN** the response grants no cross-origin access

### Requirement: Rate limits on sensitive endpoints
Sign-in, the KeyConnect API and the API key endpoints SHALL be rate-limited per client. A request over the limit SHALL get 429 and no effect.

#### Scenario: Too many key creations
- **WHEN** a client exceeds the rate limit on the API key endpoint
- **THEN** further requests get 429 until the limit window passes
- **AND** no keys are created by the rejected requests

### Requirement: Audit of admin changes, grants and key actions
Every admin change, every grant and every API key action SHALL be written to the audit log with who, what, before and after. Audit records SHALL be kept for 1 year.

#### Scenario: Key revocation is audited
- **WHEN** a user revokes an API key
- **THEN** the audit log records the user, the revocation, the key's prior status and its new status

#### Scenario: Gift is audited
- **WHEN** an owner answers an ask with "Yes, give 10%"
- **THEN** the audit log records the owner, the grant, and the gift before and after
