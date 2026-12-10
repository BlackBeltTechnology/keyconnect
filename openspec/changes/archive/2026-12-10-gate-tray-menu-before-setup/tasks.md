# Tasks

## 1. Tray menu model (`client/src-tauri/src/tray.rs`)

- [x] 1.1 Write failing L1 tests in `client/src-tauri/tests/rules.rs`: (a) `menu(None, 0, false, false)` has
      every item except Quit disabled and no metrics or API access URL; (b) `menu(Some(server), 0, false, false)`
      has Open metrics and API access enabled with their URLs, and People asking you, Ask for tokens…, Connect an
      account… and Settings… disabled; (c) `menu(Some(server), 2, false, true)` has every item enabled; (d) Linux
      Open KeyConnect is enabled in every state. Update `tray_menu_has_seven_items_in_order` to the new
      signature. Verify with `cargo test --manifest-path client/src-tauri/Cargo.toml --test rules` (fails).
- [x] 1.2 Add `enabled: bool` to `tray::Item`. Change `menu` to `menu(server: Option<&str>, waiting, linux,
      ready)` with the rule in design.md Decision 2. Verify the 1.1 tests pass.

## 2. Shell wiring (`client/src-tauri/src/shell.rs`)

- [x] 2.1 `build_menu` takes `server: Option<&str>` and `ready` and passes `item.enabled` to
      `MenuItem::with_id`. `rebuild_tray` passes `s.settings.server.as_deref()` and
      `ready = !(s.conn.is_none() || !s.settings.setup_done)`, the same expression as `status_of`'s `setup`.
      Factor it into one helper if both places use it. The start-up menu in `setup` passes `None, false`.
      `open_web` calls `tray::menu(Some(&server), 0, false, true)` with a comment that only URLs are read.
      Verify `cargo test --manifest-path client/src-tauri/Cargo.toml` passes and `cargo clippy` is clean.
- [x] 2.2 `on_menu`: for `asks`, `ask`, `connect`, `settings`, do nothing while setup is needed (read the
      shared state asynchronously like `open_web`). Verify with the 3.1 e2e case and the manual check in 4.1.

## 3. View guard (`client/ui/js/app.js`)

- [x] 3.1 Write a failing Playwright case in `client/e2e/view.spec.ts`: emit `kc://status` with
      `setup: true, server: null`, then `kc://go` with `settings`, `requests`, `ask` and `connect` in turn.
      Expect the setup window (`aria-label="KeyConnect setup"`) after each, with no Settings header or Back
      button. Then emit `kc://go signin` with a stored server and expect the sign-in step. Verify with
      `npm run test:ui --prefix client -- view.spec.ts` (fails).
- [x] 3.2 In `actions.go`, return early without changing `state.screen` or `state.sheet` when
      `state.status?.setup` is true and `s !== "signin"`. Verify the 3.1 case passes and the whole
      `view.spec.ts` suite stays green.

## 4. Docs and integration

- [x] 4.1 Manual check on macOS (`npm run tauri dev --prefix client` with an empty config dir): on first run,
      the tray menu items are greyed out except Quit; after the Server step, Open metrics and API access turn
      on; after Done, all items are enabled; after Sign out, the "Signed out after setup" scenario holds.
      Record the result in the PR.
- [x] 4.2 Update the `tray.rs` and `shell.rs` rows in `client/AGENTS.md` (enabled rule, gated start-up menu,
      `See change: gate-tray-menu-before-setup`) and the `app.js` row (the `kc://go` guard). Verify
      `openspec validate gate-tray-menu-before-setup --strict` passes.

## Workflow follow-up

- Archive the change after review (`/opsx-archive`), syncing the `desktop-client` "Tray menu" requirement.
