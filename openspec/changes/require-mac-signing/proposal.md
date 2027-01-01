# Mac releases are always signed and notarized

## Why

- **Every release so far shipped unsigned Mac apps.** Users have to remove the quarantine flag by hand or go through
  Privacy & Security before the first start. The release workflow can sign and notarize, but the `release` environment
  had no Apple secrets until now.
- **A missing secret goes unnoticed.** Without one the release still publishes unsigned Mac apps and says so only in its
  title and notes. Now that signing is set up, a lost or misnamed secret should stop the release.
- **The Mac package check fails at random.** It ejects the DMG right after the app ran from it, while macOS still holds
  the image (`hdiutil` exit 16). On a signed local build it failed 4 of 5 runs.

## What Changes

- **BREAKING (maintainers)**: a release on a version tag fails when any of the six Apple secrets is missing, and names
  the missing ones. Before, it published unsigned Mac apps. Nothing is published by such a run.
- The Mac package check retries the eject for about 10 seconds.
- Docs say that Mac releases are always signed, which secrets that needs and when the certificate expires.

Not in this change: Windows and Linux signing (each part still unsigned without its secret, and named so), dry runs
(still without secrets, Mac apps ad-hoc signed), the Tauri updater key, signing older releases again.

Mockup: skipped - no user interface change.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `release-deployment`: Apple signing secrets are mandatory for a release; Windows and Linux signing stays optional.

## Impact

- `.github/workflows/_desktop-build.yml`, `.github/scripts/macos-dmg-checks.sh`, `tests/release/`
- `README.md`, `docs/deploy.md` section 10, `client/RELEASE-CHECKLIST.md`, comments in `release.yml`, `.github/AGENTS.md`
- GitHub `release` environment: six Apple secrets (added 2027-01-01)
- No server, database or API change.

## Discipline Skills

- `security-hardening`: the gate reads signing secrets; it may print names, never values.
