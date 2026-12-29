## 1. Release gates

- [x] 1.1 Audit gate: orjson 3.13.0 exception, ends when an advisory names a fixed version (`tests/release`).
- [x] 1.2 `.github/rollback-floor`: previous-release check, release notes, `docs/deploy.md` section 4 (`tests/release`).
- [x] 1.3 Full-copy drill: documented `docker compose run` commands get the compose files from `deploy.sh export`.
