# Tasks

- [x] 1.1 Server: installer names with the address (D1). Verify: L1 (https, port, http origin, bundle unchanged), checksums docs.
- [x] 1.2 Desktop app page: three steps (download, install, sign in). Verify: L1/L3 web, axe, visual baselines.
- [x] 2.1 App: `origin.rs` (D2). Verify: Rust tests for every platform's rule, hostile names, `(1)` copies.
- [x] 2.2 App: first screen (D3). Verify: client UI tests in every theme.
- [x] 2.3 The real Linux app in a container: installer from the site to "Connected", `.deb` and AppImage
  (`client/scripts/linux-first-run.sh <slot>`; also issue #3: token in gnome-keyring, and issue #4: panel top right).
- [x] 2.4 The real macOS app from a DMG with the address in its name finds the server. Verify: `tests/origin.rs` (real disk image and
  quarantine record) and the package checks on the built apps of all six legs, green in release rehearsal 52684747828 (`2d710b1b`):
  the installer in Downloads under the website's name gives `server address from the installer's name: kc.example.com`, the plain
  name `none` (`macos-dmg-checks.sh`, `linux-package-smoke.sh`, `windows-nsis-smoke.ps1`). `.deb` and NSIS also: `keyconnect://`
  opens the installed app. Not covered by CI: a browser's quarantine record with the built app (only `tests/origin.rs`).
- [x] 2.5 `keyconnect://` reaches the AppImage (issue #3, packaging). Verify: `tests/appimage_links.rs`, `linux-package-smoke.sh`
  (`client/scripts/appimage-links.sh`) in a container.
- [x] 3.1 Passkey offer after sign-up (D4). Verify: L3 on a real Keycloak with a virtual authenticator.
- [x] 3.2 Passkey page without the name prompt and "Sign out from other devices"; offer at most once in 30 days. Verify: L1, L3.
- [x] 3.3 A new person lands on the Desktop app page (D6). Verify: L1 web, L3 incl. phone.
- [x] 4.1 Docs: members, checksums, first sign-in. Verify: docs gates.
- [x] 6.1 One browser, two people (D7). Verify: L1 websec, `tests/e2e/person-switch.spec.ts` on a real Keycloak.
- [x] 6.2 App: panel on a person's start (D11), whose app it is (D8), typed values kept, one keychain notice, reasons for an unusable
  server (D9), browser page after the app's outcome (D10). Verify: Rust, client UI, `linux-first-run.sh`.
- [x] 6.3 Website: AppImage line, .deb button, "No models yet", no "Open in app" on phones. Verify: L1 web.
- [x] 6.4 Sign-in pages: passkey button in view, password rules first, plain words. Verify: `tests/e2e/theme.spec.ts`.
- [x] 6.5 Second acceptance round: panel recovers from a lost web process (D12), the account returns when the keychain opens (D13), Enter in a
  server address, phone menu like a dialog, room above "Welcome to KeyConnect", "1 provider matches". Verify: Rust, client UI, web L1,
  `group-admin`, `plugin-built`, `linux-first-run.sh` (kills and stops the web process, locks the keychain) with .deb and AppImage. Windows
  is type-checked only, macOS compiled and not tried with a killed web process.
- [ ] 5.1 Whole path by an agent on a fresh stack: register, download, install, sign in, passkey, pi package. Verify: report without open findings.
  Progress: two walks done (last on `3fb0c99e`): every step passes, all findings fixed and covered by tests. Open: one more walk
  on the released version.
  At archive (2026-12-30): not done. The third walk, on the released version, never ran; the two walks above stand.
