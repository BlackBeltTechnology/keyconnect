# Security review (task 11.1): deployment engine, edges, workflows

Reviewer: security-review subagent, read-only (code, tests, one engine proof of concept, probes against the
staging Caddy edge, a throwaway nginx). Findings and how each was resolved in this change.

## High: both fixed

| Finding | Resolution |
|---|---|
| H1: the keycloak-external preflight ran the api image (with the Keycloak admin password) before any signature check | `up` loads the offline set and verifies every signed image before the preflight hooks (L1 test: a failing signature runs no hook). |
| H2: `KEYCONNECT_OFFLINE=1` in the setup, `.env` or environment skipped cosign for registry images | `KEYCONNECT_OFFLINE` is the engine's own record that a checked set was loaded: set anywhere else, the setup is refused (L1 tests). |

## Medium

| Finding | Resolution |
|---|---|
| M1: the offline set is checked only against a `SHA256SUMS` next to it (no GPG check by the engine) | **Open.** The release has no GPG key configured (no `.asc` files), so there is nothing to check against yet. Docs say to verify `SHA256SUMS` with the release's signature by hand. Follow-up: configure `GPG_PRIVATE_KEY`, then verify `SHA256SUMS.asc` with `gpgv` against the bundled key in `_offline_set`. |
| M2: signatures are checked on a tag, the stack runs the tag (it could change between the two) | **Open, mitigated.** Online: a tag swap between `cosign verify` and the pull needs registry write access to the release tag. Offline: the loaded set is fixed by its checksum. Follow-up: export the verified digests and run `image@digest`. |
| M3: nginx edge passed client `X-Forwarded-For`/`X-Real-IP` through on the admin hosts | Fixed: the base forwarding headers are set again in every location that sets its own (`keyconnect.conf.template`); the examples matrix runs nginx-edge. |
| M4: the `0.0.0.0/0` refusal was bypassable (space-separated lists, `/1` pairs, keywords, `;`) | Fixed: split on commas and whitespace as the edges read it, each entry a network or a DNS name, no prefix shorter than /8 (IPv6 /16) (L1 tests). |
| M5: exported compose configs (every secret) world-readable | Fixed: compose-hook runs with `umask 077`, export directories 0700 (L1 test). |
| M6: the Caddy edge did not cap bodies on `/auth/*` and the admin hosts | Fixed: default cap on `/auth/*` and before the admin gate; `verify` probes the Keycloak token endpoint too. |
| M7: release images built from a build cache other branches' jobs could write | Fixed: release cache scope is per commit (`release-<sha>-<image>`); CI and the examples drop the cache endpoint after their image builds. |

## Low

| Finding | Resolution |
|---|---|
| L1: masking gaps (environment-only secrets, non-matching names, hook output not masked) | Open follow-up. |
| L2: migrate `.env` briefly readable, values unquoted | Fixed: created 0600, every value quoted so it reads back exactly (L1 test). |
| L3: host names not validated before they enter edge configs; nginx lowercases `$host` | Fixed: `derive.py` lowercases and requires DNS names for the public and admin hosts. |
| L4: engine settings from the environment can change the verifier | Open follow-up (print the effective verifier and identity in `plan`). |
| L5: compose-hook `-f` arguments break on paths with spaces | Open follow-up (breakage, not injection). |
| L6: restore-check kept read-write bind mounts of kept services | Fixed: bind mounts are read-only in the throwaway copy (L1 test). |
| L7: every hook sees every secret | By design (D3); documented. |

## Edge contract coverage gaps (verify)

Recorded for a follow-up: encoded dot segments (`%2e%2e`), `/v3/*` and bare `/ui` in management paths, client-IP
on the admin hosts, `Set-Cookie`/`Location` redaction. The staging Caddy edge answered every encoded-dot and `;`
probe with 404/400. No bypass or open redirect in nginx's `@kc_signin`; Traefik's guards hold.

**No open High finding.**
