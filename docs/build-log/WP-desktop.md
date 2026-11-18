# WP-desktop build log

## Done (ticked)
12.2, 12.4, 12.5, 12.7, 12.8, 12.12, 12.15, 12.17, 12.18, 12.19, 12.20, 12.22, 12.23, 12.26, 12.27, 12.29, 12.33,
12.34, 12.36, 12.37, 12.40, 12.41, 12.44, 12.47, 12.51, 12.57, 12.58, 12.60, 12.63, 12.69, 10.31, 10.68.

Tests: 34 cargo L1 tests (`rules.rs` 16, `api_client.rs` 6, `flows.rs` 7, `session.rs` 4, `smoke.rs` 1) plus the
ignored `codegen.rs` (CI runs it with `--ignored`); 11 Playwright view checks (`client/e2e`, 13 runs over 3 themes).
Startup smoke: the debug binary starts and stays up (macOS).

## In progress / not ticked
- 12.1 shell is built (tray, popover placement at the icon, Linux menu with "Open KeyConnect", hide on blur,
  autostart, strict CSP, bundled view). Not ticked until the manual check 12.55 on the three OSes.
- 12.3 flows are built (wizard, PKCE sign-in with `offline_access`, keychain, device label via `PUT /api/app/device`,
  config check, deep link with confirm/switch, SSE + polling, accounts, asks, provider connect with loopback,
  updates). Its L2 tests need the real routes (all `/api/app/*` and `/api/public/config` answer 501 in wave 2).

## Next, in order
1. When WP-websec/WP-sharing/WP-accounts land the routes: L2 tests 12.9-12.11, 12.13, 12.14, 12.16, 12.21, 12.24,
   12.25, 12.28, 12.30-12.32, 12.35, 12.38, 12.42, 12.43, 12.45, 12.46, 12.48-12.50, 12.52-12.54, 12.56, 12.59,
   12.62, 12.65-12.68, 12.70-12.75, 10.30 (`tests/integration/test_desktop_*.py`, driving the Rust core: either
   a small `examples/` CLI over `session`/`events`, or the L1-style Rust tests pointed at the stack).
   Client halves already covered in L1: 12.9 (PKCE/offline_access/no secret), 12.43/12.52/12.68 (heartbeat,
   polling, dedupe), 12.49 (port busy v4/v6), 12.66 (unusable config), 12.67 (refused refresh signs out),
   12.75 (offline sign-out retries revoke), 12.38 (426 latch).
2. CI items: 12.6 (`strings` scan of release binaries; the code holds no `example.com` now), 12.39 (release workflow,
   WP-release).
3. Manual: 12.55, 12.61, 12.64.

## Decisions
- API client generation: `build.rs` generates serde types (only schemas reachable from the app's operations) and one
  async method per `/api/app/*`, `/api/public/*`, `/updates/latest.json` operation into `OUT_DIR`. Breaking change
  check = `tests/codegen.rs` (removes `PublicConfig.desktop_client_id`, expects `cargo check` to fail). Enums are
  kept as `String` so additive server values are not breaking.
- The view never holds a token: every `/api/app/*` call from the view goes through the `api` command (`Api::proxy`,
  paths under `/api/app/` only, no query). In a plain browser `bridge.js` uses same-origin `fetch` (tests).
- Issuer check: https and same origin under `/auth/`; plain http is accepted only for a loopback server (dev/test
  stacks). Typed addresses still refuse http.
- Keycloak redirect: `http://127.0.0.1:<ephemeral>/callback` (matches 10.30's loopback list).
- Sharing line joins with ", " (spec G56), not the mockup's " · ". Slider sentence uses the spec text
  ("stay yours unless you give away what you won't use").
- Settings shows the four notification switches (spec: each type switchable in Settings) instead of the mockup's one.
- Theme stored in the settings file and localStorage.
- Notification "Yes, give" answers with the asked amount; the server re-checks room; failure shows "Not enough room
  left to give".
- keyring uses the pure-Rust Secret Service backend (`async-secret-service` + `crypto-rust`): no libdbus in CI.
- `createUpdaterArtifacts` is false and the updater `pubkey` empty: WP-release sets both with the signing key.

## Contract gaps to raise (need other WPs)
- `OwnAccount.windows` has no split (owner / gifts / group); the bar shows one "Used" segment until the server adds
  `owner_pct`, `gifts_pct`, `group_pct` (the view already renders them when present). Additive, WP-sharing/WP-accounts.
- `Provider` has no "supports device code" flag, so the port-busy "Use a code instead" option (12.32) cannot be
  offered for browser providers yet. Additive field needed (WP-accounts).
- Error type for "not enough room": the view maps `keyconnect_no_room` to "Not enough room left to give"; confirm the
  `errors.Code` name with WP-sharing.
- `AppEventType` payload names used for notifications: `asker`/`owner` as Person objects, `account_label`, `amount`,
  `unit`, `room_ok`, `queue_position`, `window_label` (events.py comments list fewer; WP-sharing to include them).

## Known failures
None in `client/`. Python gates untouched by this WP.
