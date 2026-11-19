# ops/keycloak/theme/keyconnect

KeyConnect Keycloak login theme (WP-theme; design D12-D14, mockup `mockups/web/#/keycloak`). Copied into the
image by `ops/keycloak/Dockerfile` before `kc.sh build`; the realm sets `loginTheme: keyconnect`. Parent `base`:
pages not overridden here (reset/update password, configure OTP, error, info) render inside `template.ftl` with the
class hooks in `theme.properties`. Pages rendered here carry no inline script, no `on*` handler and no inline style
(e2e runs them under `script-src 'self'; style-src 'self'`). L3: `tests/e2e/theme.spec.ts`.

| File | Purpose |
|---|---|
| `login/theme.properties` | `parent=base`, `import=common/keycloak`, `locales=en`, `kc*Class` hooks mapped to mockup classes (`input`, `btn btn-primary`, `field`, `error-text`). `kcInputGroup`/`kcFormPasswordVisibility*` style Keycloak's own password fields. |
| `login/template.ftl` | Layout: brand panel (static animated quota-bar SVG generated from the mockup's seeded `quotaBars`, tagline, app screenshots per theme) + card (`header`/`subtitle` sections, message alert, try-another-way form, `socialProviders`, `info`), theme button `#kc-theme`. Macros `icon(name, extra)` (sprite `vendor/icons.svg#i-*`) and `alert(type, text)`. Params `showUser`, `anotherWayInline`. Body data-* feed `login.js` (sprite URL, SSO poll URL, auth-session hash). |
| `login/login.ftl` | Sign in: Email (`#username`), Password (`#password`) with show toggle, Forgot password?, Keep me signed in (`rememberMe`), `#kc-login`; one `#kc-error` alert for all errors (focus on password after a failed attempt); "or" divider + one `Continue with <displayName>` link per enabled IdP (`#kc-social-providers`); "Secured by Keycloak" note. |
| `login/login-otp.ftl` | Two-step verification: "Verification code" (`#otp`, field error `#otp-err`), Verify and sign in, Use a different account, Use a security key (try-another-way). |
| `login/webauthn-authenticate.ftl` | Base page with the inline script replaced by `js/webauthn.js` (inputs as `data-*` on the button). |
| `login/messages/messages_en.properties` | KeyConnect copy (`keyconnect*` keys) and overrides; wrong password, unknown email and lockout share one text. MessageFormat: write `''` for `'`. |
| `login/resources/styles/tokens.css`, `base.css`, `components.css` | Copied 1:1 from `mockups/web/styles/` (re-copy when the mockup changes). |
| `login/resources/styles/keyconnect.css` | Theme-only CSS replacing the mockup's inline styles (quota fills `q-*`, per-bar timing, `lg-*` helpers), `[hidden]`, stacked brand panel keeps the bars inside. |
| `login/resources/js/theme-boot.js` | Copied 1:1 from the mockup: applies `kc-theme-pref` / system theme before first paint. |
| `login/resources/js/login.js` | Theme button (System → Light → Dark → High contrast, `kc-theme-pref` shared with the web client), show password, client checks ("Enter your email and password.", "Enter the 6-digit code."), submit once, IdP links once, Keycloak `authChecker.js` polling (from the base theme). Also gives Keycloak's own password fields (update password, register) our eye icon. |
| `login/resources/js/passwordVisibility.js` | Empty override of the base theme's toggle script (login.js toggles; two would cancel out). |
| `login/resources/js/webauthn.js` | Calls `authenticateByWebAuthn` with the button's data-* inputs. |
| `login/resources/js/webauthnAuthenticate.js` | Keycloak 26 base copy (Apache-2.0); imports `rfc4648` by relative URL instead of the inline import map. Re-check on Keycloak upgrades. |
| `login/resources/vendor/`, `login/resources/assets/` | Geist fonts (OFL), Tabler sprite (MIT), app screenshots: copied from the mockup. |
