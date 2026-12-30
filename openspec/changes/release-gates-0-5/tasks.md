## 1. Release gates

- [x] 1.2 `.github/rollback-floor`: previous-release check, release notes, `docs/deploy.md` section 4 (`tests/release`).
- [x] 1.3 Full-copy drill: documented `docker compose run` commands get the compose files from `deploy.sh export`.
- [x] 1.4 orjson -> meteorjson in the gateway image and uv.lock; audit gate without exceptions; image test with the advisories' triggers.
