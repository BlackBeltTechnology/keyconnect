# Doubt-driven review (task 11.2): removal of the shipped stack and the release bundle

Reviewer: doubt-driven-review subagent, read-only, against base 90f54fa. Each claim with its verdict, the findings,
and how each was resolved in this change.

## 1. single-host keeps every behaviour of the old production stack: doubtful -> resolved

Held: the same 12 services (edge still `proxy`), volume names, production health timing, restart policies,
the Caddy rules (rule for rule), the backup schedule; the old stack set no logging or resource limits.

| Finding | Resolution |
|---|---|
| IPv6 no longer published (`0.0.0.0:80/443` defaults; 0.x published `80:80`, all addresses) | Edge bind defaults are now bare `80`/`443` (every address, IPv6 too) in edge-caddy, edge-traefik and edge-nginx; preflight probes a bare port on loopback (L1 tests). |
| `.env.example` inline comments became part of values; the `k1:` hint was missing (blocking) | `read_env_file` follows Compose: unquoted ` #` starts a comment, quoted values are kept whole (L1 test). Every example writes `k1:CHANGE-ME` with the right hint. The release smoke now fills `.env.example` the way an operator does (tokens replaced, comments kept), so it no longer hides this. |
| `migrate` of an internal-CA, no-port-80 install lost LiteLLM's `FORWARDED_ALLOW_IPS` | `migrate` copies staging's LiteLLM overlay (`KEYCONNECT_COMPOSE_OVERLAYS`) for that layout (L1 test). |
| Weaker edge health check, `trusted_proxies_strict`, branding mount | Accepted: deliberate or harmless (the image carries the branding). |

## 2. A 0.x operator migrates without data loss: doubtful -> resolved

Held: project name and volumes reused, BACKUP_PATH and config dir carried, secrets copied, an unused
`compose.override.yaml` never applied in 0.x production. Verified live: 0.1.8 -> 0.2.0 -> rollback (run-notes.md).

| Finding | Resolution |
|---|---|
| Every service in `compose.replicas.yaml` became a LiteLLM replica | Only services that `extends` `litellm` are replicas; anything else is named in a warning (L1 test). |
| Direct edits to the old compose files are dropped silently | Documented: the 0.x installer rewrote COMPOSE_FILE on every `up`, so supported customisation lived in `.env` and `compose.replicas.yaml`; the warning above covers the latter. A config diff tool is a follow-up. |
| Old `KEYCONNECT_COSIGN_IDENTITY`/`_KEY` in the new `.env` override the new release | Both are translated: the identity is dropped (the release sets it), a key path moves to `setup.toml` as an absolute path (L1 test). |
| Inline comments in old `.env` lines | Fixed by the Compose-compatible parser (claim 1). |

## 3. The bundle has everything offline; images.lock covers single-host: false -> resolved

| Finding | Resolution |
|---|---|
| Offline `upgrade` verified signatures against the registry before loading the set (blocking) | `upgrade` loads the checked set first; the signature check then asks no registry; a damaged set stops before the backup (L1 tests). The CI dry run had also failed on this (the smoke's `KEYCONNECT_OFFLINE_IMAGES` from the environment was ignored: engine settings are now all overridable from the environment, with a test that keeps the list complete). |
| Loaded images have tags only; modules pin `name:tag@sha256` (classic image store) | Offline, compose-hook adds an override that runs each digest-pinned image by its tag with `pull_policy: never` (`_shared/lib/offline_images.py`, L1 test), as 0.x's offline compose file did. |
| `check` did not verify the offline set | `check` verifies it (exists, listed, hash) without loading (L1 test). |
| images.lock coverage, bundle contents | Held. The wrong busybox comment in release.yml is fixed. |

## 4. Nothing references the removed files: false -> resolved

Stale lines in `.github/AGENTS.md`, `docs/architecture.md`, `ops/litellm/Dockerfile`, test docstrings and the smoke
log name are fixed. `tests/release/test_release_no_removed_files.py` now fails on any new reference outside history
(archive, CHANGELOG, build log, research) and the files that read old installs on purpose.

## 5. Nothing is pushed before sign-set and the desktop checklist: holds

`images-warm` writes the build cache only (no login, no push, read-only token); every push waits for both gates.
The `images-warm` comment wrongly claimed it ran the image checks: corrected. The shared build cache is the
repository's own (scope per image) and is trusted like its own build (stated in the workflow comment). Open
decision, not changed: `images` (the push) does not wait for the examples matrix; `publish` does.
