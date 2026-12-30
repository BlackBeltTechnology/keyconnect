# test

The stack the L2 and conformance tests run against. `ops/test-stack.sh N up` deploys it with `deploy.sh` like
any setup, in slot N (project `keyconnect-sN`, published ports + 10·N, images built locally as
`keyconnect-local/keyconnect-*:sN`), so L2 tests take the same path operators do.

```mermaid
flowchart LR
  tests([pytest on the host]) -->|127.0.0.1:8480+10N| edge[edge-caddy]
  tests -.->|127.0.0.1 test ports| api[keyconnect-api] & litellm[litellm] & litellmb[litellm-b] & keycloak & rediskc[(redis-kc)] & fake[fake-provider]
  edge --> api & litellm & litellmb & keycloak
  litellm & litellmb --> fake
  apib[api-b, opt-in] -.-> rediskc
```

Differences from `single-host`, all in this directory:

| What | Where |
|---|---|
| Local images, version `dev`, no installers image, plain HTTP on 127.0.0.1 | `setup.toml` `[settings]` |
| Test clock, internal ports on 127.0.0.1, Keycloak access log, rate limits off, the fake provider's `fake-anthropic` alias as Anthropic's host for prompt caching | `overlays/<module>.yaml` (`KEYCONNECT_COMPOSE_OVERLAYS`) |
| Fake provider (also as `fake-anthropic`), second LiteLLM replica, opt-in second keyconnect-api (`KC_EXTRA_PROFILE=api-replica`) | `modules/` |

Each module's resolved compose config is exported to `.kc-stack/keyconnect-sN/` (`KEYCONNECT_COMPOSE_EXPORT`);
`ops/test-stack.sh N <compose args>` and the tests' `kcstack.COMPOSE` address the services through it.
