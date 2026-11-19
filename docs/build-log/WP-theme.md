# WP-theme build log

## Every Keycloak page run (slot 6, with WP-websec's Authlib run)
Ticked: 11.44, 11.45 (F422). Commit `029e787`.
- Overrides (parent=base kept): login-reset-password, login-update-password, login-config-totp, login-update-profile
  (+ user-profile-commons), login-verify-email, terms, login-reset-otp, select-authenticator, webauthn-authenticate,
  webauthn-register (inline script -> `js/webauthn-register.js` + base `webauthnRegister.js` copy), webauthn-error
  (plain form), error, info, login-page-expired, logout-confirm, frontchannel-logout (redirect in login.js, hidden
  iframes), code, delete-credential. Copy overrides (errorTitle, Sign out, Back to sign in, ...). Not reachable in
  this realm and left to the class hooks: register, login-username/password, oauth-grant, IdP link pages, device
  code, recovery codes, organizations, passkeys conditional, x509, saml-post-form, update-email.
- Keycloak itself injects one inline `history.replaceState` script after POSTs (server-side, not the theme); the L3
  allows exactly that one. VERIFY_EMAIL without SMTP first shows our error page; the page itself is reached by
  re-opening the required action (L3 does both).
- L3 `keycloak-pages.spec.ts`: 15 passed in 3 consecutive runs (light, dark, contrast), with theme.spec 51 passed.
  Screenshots: test output dir per test (`tests/e2e/test-results/keycloak-pages-*/<page>.png`).
- Re-run: `eval "$(ops/test-stack.sh env 6)"; KC_BASE_URL=http://localhost:$KEYCONNECT_HTTP_PORT npx --prefix tests/e2e playwright test -c tests/e2e keycloak-pages.spec.ts theme.spec.ts`

## Done (ticked)
10.4, 10.23, 10.58, 11.26, 11.28, 11.43. Theme in `ops/keycloak/theme/keyconnect/` (see its `AGENTS.md`),
L3 in `tests/e2e/theme.spec.ts`: 12 tests x 3 theme projects = 36 passing on slot 3.

Run: `ops/test-stack.sh 3 up -d --wait --build keycloak`, then
`eval "$(ops/test-stack.sh env 3)"; KC_BASE_URL=http://localhost:$KEYCONNECT_HTTP_PORT npx --prefix tests/e2e playwright test -c tests/e2e theme.spec.ts`.
(`ops/test-stack.sh env` does not export `KC_BASE_URL`; set it as above.)

## Open
- 10.24, 11.27: done by WP-web (run 3) in `tests/integration/test_theme_remember_me.py`.
- 10.62: manual (human compares light/dark/contrast with `mockups/web/#/keycloak`). Screenshots of all three looked
  right during the build.
- 10.23 now starts at `/api/web/auth/login` (canary in the `keyconnect` realm), done by WP-web (run 3). The OTP
  test waits for `load` before submitting (login.js's client-side check raced).

## Decisions
- Dockerfile reserved COPY line: parent approved me adding it; WP-sync's commit 1bb3239 already carries it.
- `parent=base` (not `keycloak.v2`): our template replaces the layout; base pages not overridden still render
  inside it through the `kc*Class` hooks in `theme.properties`.
- No inline script: Keycloak's inline session polling / once-link / try-another-way `onclick` / WebAuthn script /
  import map are replaced by `js/login.js`, `js/webauthn.js` and a copy of `webauthnAuthenticate.js` that imports
  `rfc4648` by relative URL. No inline styles either (quota bars use classes + nth-child timing in `keyconnect.css`).
  The e2e runs the login page under `script-src 'self'; style-src 'self'`.
- Base pages still containing inline script and NOT overridden (not in D14's list): register, passkeys,
  webauthn-register, webauthn-error, recovery codes, user-profile-commons (update-profile / IdP review),
  saml-post-form, frontchannel-logout. Override them if a strict CSP is ever set on `/auth`.
- Copy: wrong password, unknown email and brute-force lockout all show "That email and password don't match. Check
  them and try again." Malformed OTP is caught client-side ("Enter the 6-digit code.", never costs a brute-force
  attempt); server-side `missingTotpMessage` is the same text; a well-formed wrong code shows "That code didn't work.
  Check your authenticator app and try again." (mockup has no copy for it).
- Footer reads "KeyConnect · Self-hosted" (the mockup's version number is not known to the theme).
- IdP button: "Continue with <display name>", GitHub icon for `providerId=github`, shield-lock otherwise.
- Mockup fix: stacked layout (≤900 px) keeps the animated bars inside the brand panel (`.lg-brand { position: relative }`).
- 10.23 "password reset" is exercised with Keycloak's update-password page (required action UPDATE_PASSWORD): the
  stack has no SMTP for the email reset link.
- OTP test users get their TOTP credential through the admin users API (`secretData`/`credentialData`); Keycloak keys
  the HMAC with the secret's UTF-8 bytes.

## Known failures (not WP-theme)
At commit time `ruff check` (identity/store.py, test_sync_rules.py, routing.py) and `pytest server` collection
(`server/api/tests/unit/sync`, SQLAlchemy asyncio import) failed from other WPs' in-flight work.
