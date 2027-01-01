# Tasks

Tests first in every group: seen red, then green.

## 1. DMG check

- [x] 1.1 `eject()` with a limited retry in `macos-dmg-checks.sh` (D4). Verify: `test_release_scripts.py`, stub `hdiutil`.
  Ran: red first, then green; 5 of 5 runs on a real DMG (1 of 5 before).

## 2. Apple secrets

- [x] 2.1 Six Apple secrets in the `release` environment (`security-hardening`). Verify: `gh secret list --env release`.
  Ran: certificate file opens with its password and holds the signing certificate; Apple accepts the notary login.
- [x] 2.2 Gate in "Signing material present" (D1). Verify in `test_release_workflows.py`, running the step's script: each of
  the six missing in turn fails on macOS with its name; all set passes; `signing: false`, Windows and Linux never fail;
  the step receives no secret value.
  Ran: red without the gate, green with it; a gate that ignores `signing` is caught.

## 3. Docs

- [x] 3.1 `README.md` Releases, `docs/deploy.md` section 10 (the six secrets, certificate expiry, re-run after a missing
  secret), workflow header comments, `.github/AGENTS.md`, `tests/release/AGENTS.md`.
- [x] 3.2 `client/RELEASE-CHECKLIST.md`: the quarantine workaround only for dry-run Mac builds; a row for the upgrade from an
  ad-hoc signed 0.5.2 (still signed in, Keychain prompt noted).
- [x] 3.3 `CHANGELOG.md` under `## Unreleased`: Mac apps are signed and notarized, what the first update may ask.
  Verify 3.x: `ops/docs-impact.py` exits 0, `tests/release/test_docs_site.py` passes.

## 4. Proof on a release candidate

- [ ] 4.1 `uv run pytest tests/release` and ruff pass; change merged to `develop`.
- [ ] 4.2 Push `vX.Y.Z-rc.1`. Verify: both macOS legs report "signed + notarized" and their DMG checks pass.
- [ ] 4.3 Download the arm64 and x64 DMG in a browser. Verify: the app starts without the quarantine workaround.
- [ ] 4.4 Upgrade an installed 0.5.2 to the candidate; record sign-in and Keychain behaviour in the checklist.
