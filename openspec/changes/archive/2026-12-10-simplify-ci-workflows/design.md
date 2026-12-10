# Design

## D1. Where the stack suites run

The old `ci.yml` `stack` matrix moves unchanged into `release.yml` as `integration` (needs `prepare`, checks out the
stamped sha, stamps the version like every release job). `fail-fast: false` keeps every part's result. `images` and
`publish` need `integration` in place of the former `conformance` job, whose steps are part `checks`.

Cost: a release waits for the slowest L2 shard (about 40 min), which runs in parallel with the desktop legs
(longer), so release wall-clock does not grow noticeably.

## D2. Pre-merge checking without CI suites

A pull request that needs the stack (a LiteLLM bump, a protocol change) is checked by running the release workflow
by hand on its branch (dry run): the same jobs, nothing published. The live suite runs on the maintainer's machine
(`KC_CONFORMANCE_LIVE=1`, with `--reruns 2`), so no workflow holds a live-account secret.

## D3. Previous-release lookup

The previous-api step lists tags with `git for-each-ref` (read only); the release "publishes nothing in a dry run"
check rejects any `git tag` text outside a tag-only step.
