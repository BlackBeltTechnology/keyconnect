# ops/keycloak/theme/keyconnect

KeyConnect Keycloak login theme (WP-theme; design D12-D14, mockup `mockups/web/#/keycloak`). Copied into the
image by `ops/keycloak/Dockerfile` before `kc.sh build`; the realm sets `loginTheme: keyconnect`. Parent `base`:
every page the realm can show is overridden here with the KeyConnect layout and components (no icon font, no
PatternFly markup); the `theme.properties` class hooks only cover base pages the realm cannot reach. L3 per page:
`tests/e2e/keycloak-pages.spec.ts` (F422). Pages rendered here carry no inline script, no `on*` handler and no inline style
(e2e runs them under `script-src 'self'; style-src 'self'`). L3: `tests/e2e/theme.spec.ts`.

| File | Purpose |
|---|---|
| `login/theme.properties` | `parent=base`, `import=common/keycloak`, `locales=en`, `kc*Class` hooks mapped to mockup classes (`input`, `btn btn-primary`, `field`, `error-text`). `kcInputGroup`/`kcFormPasswordVisibility*` style Keycloak's own password fields. |
| `login/template.ftl` | Layout: brand panel (static animated quota-bar SVG generated from the mockup's seeded `quotaBars`, tagline, app screenshots per theme) + card (`header`/`subtitle` sections, message alert, try-another-way form, `socialProviders`, `info`), theme button `#kc-theme`. Macros `icon(name, extra)` (sprite `vendor/icons.svg#i-*`) and `alert(type, text)`. Params `showUser`, `anotherWayInline`. Body data-* feed `login.js` (sprite URL, SSO poll URL, auth-session hash). |
| `login/login.ftl` | Sign in: Email (`#username`), Password (`#password`) with show toggle, Forgot password?, Keep me signed in (`rememberMe`), `#kc-login`; passkeys (realm passwordless policy, passkeys on): email `autocomplete="username webauthn"`, hidden `#webauth` form and "Use a passkey" (`#authenticateWebAuthnButton`, inputs as data-* for `js/passkeys.js`); one `#kc-error` alert for all errors (focus on password after a failed attempt); "or" divider + one `Continue with <displayName>` link per enabled IdP (`#kc-social-providers`); "Secured by Keycloak" note.; "No account? Sign up" (`#kc-registration`) when registration is on. See change: keyconnect-owns-membership. |
| `login/register.ftl` | Sign up (`#kc-register-form`): profile fields (user-profile-commons), `#password`, `#password-confirm`, `#kc-register`, back to sign in; email verified by mail. See change: keyconnect-owns-membership. |
| `login/login-reset-password.ftl`, `login-update-password.ftl`, `login-config-totp.ftl`, `login-update-profile.ftl`, `login-verify-email.ftl`, `terms.ftl`, `login-reset-otp.ftl`, `select-authenticator.ftl`, `webauthn-register.ftl`, `webauthn-error.ftl`, `error.ftl`, `info.ftl`, `login-page-expired.ftl`, `logout-confirm.ftl`, `frontchannel-logout.ftl`, `code.ftl`, `delete-credential.ftl` | Keycloak's other pages in the KeyConnect card (template macros `textField`, `passwordField`, `submit`, `cancelAction`, `logoutOtherSessions`, `backToLogin`, `backToApplication`); Keycloak's ids and field names kept; base inline scripts moved out (webauthn-error is a plain form, front-channel redirect in `login.js`). |
| `login/user-profile-commons.ftl` | `userProfileFormFields` with our field/input/select/textarea (text and html5-*, textarea, select, radio/checkbox lists). |
| `login/login-otp.ftl` | Two-step verification: "Verification code" (`#otp`, field error `#otp-err`), Verify and sign in, Use a different account, Use a security key (try-another-way). |
| `login/webauthn-authenticate.ftl` | Passkey sign-in in our card (authenticator list, `#authenticateWebAuthnButton` with inputs as `data-*` for `js/webauthn.js`). |
| `login/messages/messages_en.properties` | KeyConnect copy (`keyconnect*` keys) and overrides; wrong password, unknown email and lockout share one text. MessageFormat: write `''` for `'`. |
| `login/resources/styles/tokens.css`, `base.css`, `components.css` | Copied 1:1 from `mockups/web/styles/` (re-copy when the mockup changes). |
| `login/resources/styles/keyconnect.css` | Theme-only CSS replacing the mockup's inline styles (quota fills `q-*`, per-bar timing, `lg-*` helpers), `[hidden]`, stacked brand panel keeps the bars inside. |
| `login/resources/js/theme-boot.js` | Copied 1:1 from the mockup: applies `kc-theme-pref` / system theme before first paint. |
| `login/resources/js/login.js` | Theme button (System → Light → Dark → High contrast, `kc-theme-pref` shared with the web client), show password, client checks ("Enter your email and password.", "Enter the 6-digit code."), submit once, IdP links once, Keycloak `authChecker.js` polling (from the base theme). Front-channel logout continues to `a[data-logout-redirect]` after load. Also gives Keycloak's own password fields (update password, register) our eye icon. |
| `login/resources/js/passwordVisibility.js` | Empty override of the base theme's toggle script (login.js toggles; two would cancel out). |
| `login/resources/js/webauthn.js` | Calls `authenticateByWebAuthn` with the button's data-* inputs. |
| `login/resources/js/passkeys.js`, `passkeysConditionalAuth.js` | Sign-in form passkeys: autofill (conditional mediation) on load and the "Use a passkey" button; the second is the Keycloak 26.8 base copy (Apache-2.0). Re-check on Keycloak upgrades. |
| `login/resources/js/webauthn-register.js`, `webauthnRegister.js` | Register button (data-* inputs) and the Keycloak 26 base copy (Apache-2.0, `rfc4648` by relative URL). Re-check on Keycloak upgrades. |
| `login/resources/js/webauthnAuthenticate.js` | Keycloak 26 base copy (Apache-2.0); imports `rfc4648` by relative URL instead of the inline import map. Re-check on Keycloak upgrades. |
| `login/resources/img/favicon.ico` | KeyConnect key favicon (16/32/48) from `assets/brand/generate.sh`. Linked from `template.ftl` (`<link rel="icon">`; the head is ours, not the base theme's). |
| `login/resources/vendor/`, `login/resources/assets/` | Geist fonts (OFL), Tabler sprite (MIT), app screenshots: copied from the mockup. |
