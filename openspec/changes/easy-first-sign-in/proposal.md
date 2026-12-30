# Easy first sign-in

## Why
A new person should get from "register" to "connected" without knowing a server address: register, download the app, install
it, sign in with the browser, done. Today the app asks for the server address on first start.

## What Changes
- The website offers every installer under a name that ends in its own address (`KeyConnect-0.5.0-arm64@kc.example.com.dmg`).
  The bytes (and signatures) stay identical for every server.
- On first start the app reads that name and opens on one screen: the server's name and **Sign in**. A download from GitHub
  or anywhere else has no address in its name, so the app asks for it as before.
- After signing up, a person is offered a passkey without typing the new password again, when Keycloak allows it.
- The Linux AppImage registers `keyconnect://` itself (issue #3, packaging).
- The Desktop app page shows the path as steps: download, install, sign in.

## Capabilities
### Modified Capabilities
- `desktop-client`: server address from the installer's name; one-step first sign-in.
- `web-frontend`: installer names carry the server address; steps on the Desktop app page.
- `web-security`: passkey offer after sign-up.

## Impact
`client/src-tauri/src/` (new `origin.rs`, `shell.rs`), `client/ui`, `server/api/.../routes/releases.py`, `server/web/src/views/download.js`,
`ops/keycloak/`, docs (members, checksums).

## Discipline Skills
`security-hardening` (untrusted file name becomes a sign-in target), `doubt-driven-review`.
