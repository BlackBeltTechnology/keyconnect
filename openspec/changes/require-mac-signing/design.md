# Design

## Context

`release.yml` calls `_desktop-build.yml` with `signing: true` on a version tag. Its step "Signing material present" sets
`os_signed` and `notarized` from the secrets that exist; the build then uses a Developer ID or falls back to an ad-hoc
signature. `images` needs `sign-set` and `desktop-checklist`, and both need `desktop`, so a failed Mac leg stops the run
before any image, release or npm package is published.

Checked on an Apple silicon Mac with 0.5.2 (2027-01-01): the certificate signs, Apple notarized the app in 21 seconds,
`spctl` reports "Notarized Developer ID" and the DMG checks pass. The app was signed by hand, because Apple's timestamp
server was unreachable over IPv6 from that network. Tauri's own signing and the Intel build have not run yet.

## Goals / Non-Goals

- Goal: no version tag can publish a Mac app that is not signed and notarized.
- Goal: the Mac package check does not fail because macOS is slow to release the image.
- Non-goal: mandatory Windows or Linux signing; testing signing in a dry run.

## Decisions

### D1 The gate sits in "Signing material present"

On a macOS leg with `inputs.signing`, the step fails unless all six secrets are set: `APPLE_CERTIFICATE`,
`APPLE_CERTIFICATE_PASSWORD`, `APPLE_SIGNING_IDENTITY`, `APPLE_ID`, `APPLE_PASSWORD`, `APPLE_TEAM_ID`. It runs before the
build, so it fails within minutes. The step gets only `secrets.X != ''` for each and prints the missing names.

- Not in `stamp` or `prepare`: they run outside the `release` environment and cannot see its secrets. A new job only for
  this would be one more job with access to them.
- Not in `publish`: images are public by then.

The tag has already moved to its stamp commit when the gate fails. That is safe: add the secret and re-run the failed
jobs; `master` and `develop` have not moved.

### D2 No switch to allow an unsigned release

A switch would bring back the silent fallback. If Apple signing is ever unavailable for long, reverting the gate is a
reviewed one-step change.

### D3 Wrong or expired material is left to the build

The gate checks presence only. Tauri stops when the certificate can't be imported, signing fails or Apple refuses the
app, and `macos-dmg-checks.sh` runs `spctl` with `NOTARIZED=1`. An empty secret counts as missing.

### D4 Eject is retried, with a limit

`eject()` tries `hdiutil detach` up to 10 times, one second apart, then fails with a message. `-force` was rejected: it
would hide a process that really stays on the image.

### D5 A dry run stays without secrets

The gate depends on `inputs.signing`, false in a dry run. Signing is proven with a release candidate tag
(`vX.Y.Z-rc.N`), published as a pre-release and never Latest.

## Risks / Trade-offs

- [Apple's notary service is down] → the release waits; re-run the failed jobs.
- [The certificate expires on 2028-01-10] → releases fail from then on. The date is in `docs/deploy.md`; apps signed
  before stay valid because their signatures are timestamped.
- [The app-specific password is shared with another project] → revoking it there stops KeyConnect releases. A separate one
  is recommended.
- [The signature changes from ad-hoc to Developer ID] → macOS may ask once for Keychain access, or users may have to sign
  in again. Not tested; the release candidate's checklist covers the upgrade from 0.5.2.

## Migration Plan

Compatibility: installed apps update as before, the Tauri updater key does not change. No data migration.
Order: merge to `develop`, tag a release candidate, sign off the checklist, tag the release.
Rollback: revert the gate commit. Deleting the secrets no longer gives unsigned releases, it stops them.

## Open Questions

None.
