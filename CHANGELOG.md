# Changelog

## 0.1.1

First release (0.1.0 was never published).

### Features

- Gateway: a thin plugin on unmodified, auto-updated LiteLLM (extension points only); no silent message drops and
  no lost thinking signatures, checked by the recorded protocol conformance suite.
- Subscription accounts: OAuth subscription accounts and API keys connected per user, routed through one key.
- Quota sharing inside Keycloak groups: weekly budgets, share requests ("asks") with answers from the app or a
  notification.
- Identity and security: Keycloak sign-in, a backend-for-frontend web session, security headers, secrets kept out
  of the images.
- Usage KPIs per user; LiteLLM admin from the web client.
- Web client (Vite) and the KeyConnect desktop app (Tauri 2) for macOS, Windows and Linux: tray app, system
  notifications, self-update.
- Server release: `keyconnect-server-0.1.1.tar.gz` (compose stack pinned to image digests, `install.sh`) and offline
  image sets for amd64 and arm64; see docs/deploy.md "Deploy from a release".

- Several accounts per provider with your own names ("Claude", "Claude 2"); the browser and the app show the real
  sign-in result; a refused duplicate names the provider account's email; "Copy sign-in link" for a private window.
- Claude Code compat for Claude subscription accounts (on by default; admin can turn it off) and per-model cooldown
  on a model-specific 429.
- Passkeys as the main sign-in (Touch ID, Windows Hello, phone); password + one-time code stays as fallback.
- Metrics pages and the desktop popover refresh themselves; People lists every group member.

### Unsigned in this release

- macOS .dmg (arm64, x64): no Developer ID, not notarized (ad-hoc signature). First start: `xattr -dr com.apple.quarantine /Applications/KeyConnect.app`, or System Settings > Privacy & Security > Open Anyway (right-click > Open no longer works on macOS 15+).
- Windows Setup.exe and portable .zip (x64, arm64): no Authenticode signature: SmartScreen "Run anyway".
- Linux AppImage and .deb, server bundle and offline image sets: no detached GPG signatures; verify with SHA256SUMS.
- Signed: the app update files (Tauri updater `.sig`) and the container images (cosign keyless).
