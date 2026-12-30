# `meteorjson` now, LiteLLM 1.112 later

## `orjson` in the gateway
LiteLLM 1.109.1 needs `orjson`; 3.13.0, the newest, has GHSA-8w9h-qcf8-jg86, GHSA-gxwc-9pfr-x84p and
GHSA-x24x-6cph-g679 and no fixed release. `ops/litellm/Dockerfile` replaces it with `meteorjson` 3.13.0
([Trail of Bits' fork](https://github.com/trailofbits/meteorjson), PyPI trusted publishing from that repository) and
`meteorjson-orjson` 0.1.0, its opt-in shim: a `.pth` file adds an import finder, so `import orjson` loads
`meteorjson`. No distribution is named `orjson` and no version is faked. Proof:
`tests/release/test_release_supply_chain.py` runs the three triggers on the official image (all reproduce) and on ours
(none).

**The fork is maintained until 2027-05-31.** Leave it before then: move to a LiteLLM that no longer needs `orjson`.

Licences are those of `orjson`: MPL-2.0 AND (Apache-2.0 OR MIT), shim MPL-2.0; the wheels ship their licence files and
a CycloneDX SBOM in `dist-info`. The repository keeps no licence inventory of its own.

`meteorjson` 3.13.0 has three medium advisories of its own, published on GitHub without a fixed release (checked
2026-12-30; not in OSV): GHSA-qrww-563p-hxwh (a `tzinfo` that raises crashes datetime serialisation), GHSA-42ff-wvjr-wm4m
(a crafted NumPy datetime array), GHSA-qqhf-38q8-r27p (dataclass namespaces kept alive). None is reachable from JSON a
client sends. Upgrade when a release fixes them.

## Why LiteLLM 1.112 waits
No 1.109.x release has the upstream switch to `meteorjson`. 1.112.9 was tried (branch `work/e-litellm`, full findings in
its copy of this file): its Rust `/v1/messages` path strips thinking blocks and resends with no way to turn that off, and
a retried stream skips the custom routing strategy.
