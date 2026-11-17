# web-security Specification

## Purpose
Defines how the KeyConnect web client, desktop app, server API and admin sites are protected: client authentication classes, the Caddy auth gate and host split, Keycloak sign-in with PKCE, server-held sessions, second factor and step-up for admin hosts, the desktop sign-in and "Open in app" hand-off, per-request authorization, browser hardening, outbound fetch limits, log hygiene, rate limits, audit and operator alerts.

## ADDED Requirements

### Requirement: Every route belongs to one authentication class
Each route SHALL use exactly one authentication class: browser routes use a `__Host-` session cookie plus a CSRF token; desktop routes use a Keycloak bearer access token from a public PKCE client with no CSRF token; `/v1` inference routes use an API key; public routes need no authentication. Requests without valid credentials for their class SHALL get 401.

#### Scenario: Desktop bearer token without CSRF
- **WHEN** the desktop app calls `POST /api/asks` with a valid Keycloak bearer token and no CSRF token
- **THEN** the request is accepted

#### Scenario: Session cookie on a desktop route
- **WHEN** a browser calls a bearer-only desktop route with only a session cookie
- **THEN** the response is 401

### Requirement: Only update files and health are public
Only the app update manifest, the app update artifacts at their stable URLs and `/healthz` SHALL be served without authentication; update files SHALL be protected by signatures (see release-deployment). Every web page and KeyConnect API route SHALL require a session: an unauthenticated API request gets 401 and an unauthenticated page request is redirected to the Keycloak login.

#### Scenario: Anonymous page request
- **WHEN** a browser without a session opens `/metrics`
- **THEN** it is redirected to the Keycloak login under `/auth`

#### Scenario: Anonymous API request
- **WHEN** a client without a session calls a KeyConnect API route under `/api`
- **THEN** the response is 401 and contains no data

#### Scenario: Public update manifest
- **WHEN** a client without credentials fetches the app update manifest
- **THEN** the manifest is returned with its signature

### Requirement: Installers need a session and a signed URL
Installers on the Desktop app page SHALL be served only to a signed-in user through short-lived signed URLs.

#### Scenario: Expired installer link
- **WHEN** someone opens an installer download URL after its signature has expired
- **THEN** the download is refused

### Requirement: Caddy forward_auth gates every host
Caddy SHALL send every request on every host through `forward_auth` to keyconnect-api `/internal/authz`. `<domain>` SHALL serve the web client, `/api`, `/auth` and `/v1`; `gateway.<domain>` SHALL serve the LiteLLM admin site; `kcadmin.<domain>` SHALL serve the Keycloak admin console. `/auth/admin` SHALL be blocked on `<domain>`.

#### Scenario: Keycloak admin console blocked on the main host
- **WHEN** anyone requests `https://<domain>/auth/admin/master/console`
- **THEN** the request is refused with 404 and never reaches Keycloak

#### Scenario: Admin console on its own host
- **WHEN** an admin with a valid admin-host session opens `https://kcadmin.<domain>/`
- **THEN** the Keycloak admin console is served

### Requirement: Admin hosts use their own admin session
`gateway.<domain>` and `kcadmin.<domain>` SHALL use their own host-scoped OIDC session cookie, issued only to a user with the `keyconnect-admin` role, a second factor and a recent authentication. A member session or a `<domain>` session cookie SHALL NOT open an admin host.

#### Scenario: Member opens the gateway host
- **WHEN** a signed-in member without the `keyconnect-admin` role opens `https://gateway.<domain>/`
- **THEN** access is refused with 403

#### Scenario: Main-host cookie not accepted
- **WHEN** an admin with only a `<domain>` session cookie opens `https://gateway.<domain>/`
- **THEN** the admin is sent through the admin-host sign-in first

### Requirement: LiteLLM management paths are not reachable by members
LiteLLM management paths (`/key/*`, `/model/*`, `/team/*`, `/user/*`, `/reload/*`, `/config/*`, `/global/*`, `/spend/*` and other non-inference paths) SHALL be blocked on `<domain>` and allowed on `gateway.<domain>` only for an admin-host session. keyconnect-api SHALL reach LiteLLM management only on the internal compose network.

#### Scenario: Management path on the main host
- **WHEN** a client with a valid API key calls `POST https://<domain>/key/generate`
- **THEN** the request is refused with 404 and never reaches LiteLLM

#### Scenario: Management path on the gateway host
- **WHEN** an admin with a valid admin-host session calls `GET https://gateway.<domain>/key/list`
- **THEN** the request reaches LiteLLM

### Requirement: LiteLLM UI login with a virtual key is disabled
The LiteLLM admin site SHALL NOT accept a sign-in with a virtual key; only the admin-host session gives access.

#### Scenario: Virtual key sign-in refused
- **WHEN** someone tries to sign in to the LiteLLM admin site with a member's `sk-kc-` key
- **THEN** the sign-in is refused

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
The web client SHALL sign in with the OIDC Authorization Code flow with PKCE, run by the server as a backend-for-frontend. OIDC tokens SHALL stay on the server. The browser SHALL hold only a `__Host-` session cookie marked HttpOnly, Secure and SameSite=Strict. No token SHALL appear in localStorage, sessionStorage or any URL.

#### Scenario: Browser holds only the session cookie
- **WHEN** a user completes sign-in
- **THEN** the browser has a `__Host-` cookie with HttpOnly, Secure and SameSite=Strict
- **AND** no access, refresh or ID token is present in browser storage or the address bar

#### Scenario: Missing PKCE rejected
- **WHEN** an authorization code is redeemed without the matching PKCE verifier
- **THEN** the token exchange fails and no session is created

### Requirement: Sessions are short-lived and end with Keycloak
Access tokens SHALL be short-lived and refresh tokens SHALL rotate on use. KeyConnect sessions SHALL have an idle timeout of 8 hours and an absolute timeout of 30 days. Sign-out SHALL end the Keycloak session (RP-initiated logout), and a Keycloak back-channel logout SHALL end the matching KeyConnect session.

#### Scenario: Sign out ends the Keycloak session
- **WHEN** a user clicks Sign out in the web client
- **THEN** the KeyConnect session cookie is cleared and the Keycloak session ends
- **AND** opening `/metrics` again leads to the Keycloak login

#### Scenario: Admin ends a session in Keycloak
- **WHEN** an admin logs a user out from the Keycloak admin console
- **THEN** that user's next KeyConnect request gets 401 or a redirect to the login

#### Scenario: Idle timeout
- **WHEN** a session has been idle for 8 hours and 1 minute
- **THEN** the next request is treated as unauthenticated

#### Scenario: Absolute timeout
- **WHEN** a session in constant use reaches 30 days since sign-in
- **THEN** the next request is treated as unauthenticated

### Requirement: Second factor and step-up for admin hosts
MFA with WebAuthn or TOTP SHALL be configurable in Keycloak and shown on the themed login page. KeyConnect has no admin actions of its own (see litellm-admin); the Keycloak client of the admin hosts SHALL require a second factor and a recent authentication (`max_age`), so an admin session never rides on an old member login.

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

### Requirement: Desktop refresh tokens rotate with reuse detection
The Keycloak desktop client SHALL have "Revoke refresh token" on, so each refresh token is single use and reuse of an old refresh token ends the session.

#### Scenario: Old refresh token reused
- **WHEN** a refresh token that was already used is sent to Keycloak again
- **THEN** the refresh is rejected and the desktop session it belongs to ends

### Requirement: Users can revoke signed-in devices
The web client's account menu SHALL list the user's signed-in devices (Keycloak sessions of the desktop client) with a Revoke action that ends that session.

#### Scenario: Device revoked
- **WHEN** a user clicks Revoke next to "MacBook Pro" in the signed-in devices list
- **THEN** that desktop session ends and the app's next API call gets 401

### Requirement: Open in app carries only the server address
"Open in app" SHALL open `keyconnect://open?server=<server URL>` carrying only the server address and no token or code. On first use for a server the app SHALL show the server host and ask the user to confirm, then run its own Keycloak PKCE sign-in in the system browser.

#### Scenario: Link carries no credential
- **WHEN** a user clicks "Open in app" on `https://keyconnect.example.com`
- **THEN** the opened link is `keyconnect://open?server=https://keyconnect.example.com` with no other parameter

#### Scenario: First use asks to confirm the server
- **WHEN** the app receives the link for a server it has never used
- **THEN** it shows "keyconnect.example.com" and asks the user to confirm before signing in

#### Scenario: Sign-in after confirming
- **WHEN** the user confirms and already has a Keycloak session in the browser
- **THEN** the app runs its PKCE sign-in in the system browser and is signed in without entering a password

### Requirement: Authorization is checked on every request from the token
Group isolation and the admin role SHALL be checked on every API call, using only the server-side token, never group, user or role values sent by the client. Admin cross-tenant reads are defined in identity.

#### Scenario: Member asks for all groups
- **WHEN** a member sends a usage request with scope "all"
- **THEN** the response is 403 and contains no data

#### Scenario: Member names another group
- **WHEN** a member of "platform" requests data with group "data" in the query
- **THEN** the request is refused with 403 and no "data" records are returned

### Requirement: Browser hardening headers
Every response served by keyconnect-api SHALL carry a strict Content-Security-Policy with no inline script and `frame-ancestors 'none'`, HSTS without preload by default (preload is an operator option), `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. Keycloak SHALL keep its own headers for `/auth`.

#### Scenario: Headers present
- **WHEN** any web client page is fetched
- **THEN** the response has a CSP without `unsafe-inline` for scripts and with `frame-ancestors 'none'`
- **AND** it has HSTS without `preload`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`

#### Scenario: Operator enables preload
- **WHEN** the operator sets the HSTS preload option
- **THEN** the HSTS header includes `preload`

#### Scenario: Theme bootstrap is an external file
- **WHEN** the web client page HTML is inspected
- **THEN** it contains no inline script and the theme bootstrap loads from an external file

### Requirement: CSRF and CORS protection
Every state-changing browser request authenticated by session cookie SHALL require a valid CSRF token. CORS SHALL allow only the site's own origin.

#### Scenario: Missing CSRF token
- **WHEN** a POST that creates an API key arrives with a session cookie and without a valid CSRF token
- **THEN** it is rejected with 403 and no key is created

#### Scenario: Foreign origin
- **WHEN** a page on another origin calls the KeyConnect API from the browser
- **THEN** the response grants no cross-origin access

### Requirement: Outbound fetches are SSRF-guarded
Every outbound fetch from keyconnect-api SHALL go only to hosts allowlisted in the source or provider definition, over HTTPS, to a resolved public address (not private, link-local, loopback or ULA), without following redirects, with a 30 second timeout and a size cap.

#### Scenario: Private address refused
- **WHEN** an allowlisted host name resolves to 10.0.0.5
- **THEN** keyconnect-api does not connect and logs the refusal

#### Scenario: Redirect not followed
- **WHEN** a catalog source answers with a 302 to another host
- **THEN** keyconnect-api does not follow it and treats the fetch as failed

#### Scenario: Plain HTTP refused
- **WHEN** a provider definition names an `http://` URL
- **THEN** keyconnect-api refuses the fetch

### Requirement: Client IP is Caddy's remote address
Caddy SHALL trust no proxies, and the client IP used for rate limits and logs SHALL be the remote address Caddy sees. Forwarded headers sent by clients SHALL be ignored.

#### Scenario: Spoofed forwarded header
- **WHEN** a client sends `X-Forwarded-For: 1.2.3.4`
- **THEN** rate limits and logs use the client's actual remote address

### Requirement: Logs contain no content or secrets
No service log SHALL contain prompts, completions, OAuth or session tokens, API keys or the LiteLLM master key. LiteLLM SHALL run with `store_prompts_in_spend_logs: false` and no verbose body logging. A log-scrubbing test SHALL gate releases.

#### Scenario: Log-scrubbing test
- **WHEN** the release test sends a request containing the marker prompt "kc-canary-7731" with a known API key and then searches all service logs
- **THEN** neither the marker, the completion, the API key nor the master key appears in any log

#### Scenario: Spend logs hold no prompts
- **WHEN** a model request completes
- **THEN** the LiteLLM spend log row for it has no prompt or response content

### Requirement: Rate limits on sensitive endpoints
Sign-in, the KeyConnect API and the API key endpoints SHALL be rate-limited per client. A request over the limit SHALL get 429 and no effect. Per-key model request limits are defined in identity.

#### Scenario: Too many key creations
- **WHEN** a client exceeds the rate limit on the API key endpoint
- **THEN** further requests get 429 until the limit window passes
- **AND** no keys are created by the rejected requests

### Requirement: Audit events are append-only and kept for one year
Every admin change, grant and API key action SHALL be written to an append-only `audit_events` table in the KeyConnect database with who, what, before, after and source. Records SHALL be kept for 1 year and included in backups. No service SHALL update or delete an audit row before it expires.

#### Scenario: Key revocation is audited
- **WHEN** a user revokes an API key
- **THEN** `audit_events` records the user, the revocation, the key's prior status, its new status and source "web"

#### Scenario: Gift is audited
- **WHEN** an owner answers an ask with "Yes, give 10%"
- **THEN** `audit_events` records the owner, the grant, and the gift before and after

#### Scenario: Audit rows cannot be changed
- **WHEN** the keyconnect-api database role attempts an UPDATE on `audit_events`
- **THEN** the database rejects it

### Requirement: LiteLLM-side edits are audited with the best known actor
An edit made in the LiteLLM admin site and found by reconcile SHALL be audited with the actor taken from the `gateway.<domain>` auth gate access log when one admin request matches within the reconcile window, and otherwise with actor "unknown admin (LiteLLM admin site)".

#### Scenario: Actor matched
- **WHEN** reconcile finds a key edited in LiteLLM and the gate log shows admin Ben changed it inside the window
- **THEN** the audit record names Ben with source "LiteLLM admin site"

#### Scenario: Actor not matched
- **WHEN** reconcile finds an edit with no matching gate log entry
- **THEN** the audit record names "unknown admin (LiteLLM admin site)"

### Requirement: Operator alerts go to a configurable webhook
keyconnect-api SHALL send operator alerts to a configurable webhook for: backup failure, model catalog older than 6 hours, reconcile drift (see litellm-admin), refresh failures on more than 20% of accounts, and a burst of failed sign-ins on an admin host.

#### Scenario: Stale catalog alert
- **WHEN** the last successful catalog update is 6 hours and 1 minute old
- **THEN** one alert "Model catalog is stale" is posted to the webhook

#### Scenario: Refresh failure rate alert
- **WHEN** 3 of 10 connected accounts are in "refresh failing" state
- **THEN** an alert naming the 30% refresh failure rate is posted to the webhook

#### Scenario: Admin sign-in failure burst
- **WHEN** 10 sign-ins to `gateway.<domain>` fail within 5 minutes
- **THEN** an alert naming the admin host is posted to the webhook
