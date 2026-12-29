# Tasks

- [x] 1.1 Server: installer names with the address (D1). Verify: L1 (https, port, http origin, bundle unchanged), checksums docs.
- [x] 1.2 Desktop app page: three steps (download, install, sign in). Verify: L1/L3 web, axe, visual baselines.
- [x] 2.1 App: `origin.rs` (D2). Verify: Rust tests for every platform's rule, hostile names, `(1)` copies.
- [x] 2.2 App: first screen (D3). Verify: client UI tests in every theme.
- [x] 2.3 The real Linux app in a container: installer from the site to "Connected", `.deb` and AppImage
  (`client/scripts/linux-first-run.sh <slot>`; also issue #3: token in gnome-keyring, and issue #4: panel top right).
- [ ] 2.4 The real macOS app from a DMG with the address in its name finds the server. (Done: the lookup itself on macOS, with a real
  disk image and a quarantine record, `tests/origin.rs`. Open: the built app started from such a DMG.)
- [x] 3.1 Passkey offer after sign-up (D4). Verify: L3 on a real Keycloak with a virtual authenticator.
- [x] 3.2 Passkey page without the name prompt and "Sign out from other devices"; offer at most once in 30 days. Verify: L1, L3.
- [x] 3.3 A new person lands on the Desktop app page (D6). Verify: L1 web, L3 incl. phone.
- [x] 4.1 Docs: members, checksums, first sign-in. Verify: docs gates.
- [ ] 5.1 Whole path by an agent on a fresh stack: register, download, install, sign in, passkey, pi package. Verify: report without open findings.
