# Spike: Traefik v3 as a KeyConnect edge (change modular-server-deployment, task 1.1)

## Question

Can Traefik express every `edge-route-contract` rule natively, with no KeyConnect code in front of it?

## Setup

- **Traefik:** 3.8.0 (go1.27.4). Static config file plus file provider.
- **Network:** a throwaway Docker network `10.99.0.0/24`.
- **Upstreams:** `traefik/whoami` stands in for `litellm` and `keyconnect-api`. It echoes the request line and headers, so "the upstream saw it" is observable.
- **Auth server:** a 20-line Python auth server for `/internal/authz`. It returns 200 + `X-KeyConnect-User: real-admin` for cookie `adm=1`, else 401.
- **Probes:** raw request targets via `http.client` (`skip_host`, unnormalised paths) and `curl --path-as-is`.

## Verdict

**PARTIAL.** Traefik 3.8 enforces every rule that blocks a request (allowlist, management paths, `/internal`, dot segments, `%2F`, gate, body caps, header and query redaction). It differs from the contract in three places:

1. **`//` can be refused, not collapsed.** Traefik cannot rewrite a path and then route it. `sanitizePath: true` collapses `//`, but it also resolves `.`/`..` before routing, so dot segments can no longer be refused. The only safe setting is `sanitizePath: false` plus a router that answers 404 to any `//`. (With `sanitizePath: false` and no such router, Traefik answers 307 to the cleaned path.)
2. **Client IP is appended, not replaced.** For a peer outside `forwardedHeaders.trustedIPs`, Traefik drops the client's `X-Forwarded-For` and sends the peer address, which is correct. For a trusted peer it sends `X-Forwarded-For: <client chain>, <trusted peer>` and sets `X-Real-Ip` to the trusted peer. keyconnect-api today takes the **last** entry, which would be the load balancer.
3. **The access log path is all or nothing.** `RequestPath` holds path + query and there is no query-free field. The only way to keep query strings out of the access log is to drop `RequestPath` entirely, so the log has no path.

## Results per rule

| Contract rule | Result | How |
|---|---|---|
| Only 3 POST paths reach LiteLLM | ✅ | `Host && Method(POST) && Path(...)` router → litellm; `PathPrefix(/v1/)` router → deny 404 |
| Management paths 404 on main host | ✅ | explicit deny router per path prefix (spike: default route went to api, so it needs the list) |
| `/internal/*` 404 every host | ✅ | priority router, deny 404 |
| 404/400 without any upstream | ✅ | `ipAllowList` with an unroutable `sourceRange` (`192.0.2.255/32`) and `rejectStatusCode: 404` / `400`, on service `noop@internal`. `noop@internal` alone answers **418**. |
| Admin hosts behind auth, fail closed | ✅ | `forwardAuth` (`authResponseHeaders: [X-KeyConnect-User]`); auth server down → **500**, upstream never called |
| Client `X-KeyConnect-User` stripped | ✅ | `headers.customRequestHeaders: {X-KeyConnect-User: ""}` before `forwardAuth`; forged value never reaches upstream; admin gets `real-admin` |
| `//` collapsed | ⚠️ refuse only | `sanitizePath: false` + `PathRegexp(//)` → deny 404 |
| `.`/`..` segments 404 | ✅ | `sanitizePath: false` + `PathRegexp((^|/)\.\.?(/|$))` → deny 404 (`/api/web/./me` 404; with `sanitizePath: true` it is cleaned and **served**) |
| `%2F` 400 except `/v1/models/` | ✅ | entryPoint `encodedCharacters.allowEncodedSlash: true` (default **false** rejects `%2F` everywhere, model ids too) + router `PathRegexp((?i)%2f) && !PathPrefix(/v1/models/)` → deny 400; `/v1/models/anthropic%2Fclaude` reaches api raw |
| Body caps, 413, declared `Content-Length` | ✅ | `buffering.maxRequestBodyBytes`; 2 MB body and a declared 5 MB `Content-Length` without body both 413 |
| Client IP | ⚠️ appended | see Verdict 2 |
| Access log: no credentials | ✅ | `accessLog.fields.headers.defaultMode: drop` |
| Access log: no query | ⚠️ no path | `fields.names.RequestPath: drop` |
| Error log: no query / credentials | ✅ | upstream down, `log.level: DEBUG`: canary `Authorization` and `?sig=` appear 0 times |

## Working configuration (tested)

Static:

```yaml
entryPoints:
  web:
    address: ":80"
    forwardedHeaders:
      trustedIPs: ["<operator front proxy CIDRs>"]
    http:
      sanitizePath: false          # keep raw path so dot segments can be refused
      encodedCharacters:
        allowEncodedSlash: true    # needed for /v1/models/{id}; refused elsewhere by router
accessLog:
  format: json
  fields:
    defaultMode: keep
    names:
      RequestPath: drop            # path+query in one field; dropped
    headers:
      defaultMode: drop
```

Dynamic (main host `kc.test`, LiteLLM admin host `gateway.kc.test`):

```yaml
http:
  middlewares:
    deny404: {ipAllowList: {sourceRange: ["192.0.2.255/32"], rejectStatusCode: 404}}
    deny400: {ipAllowList: {sourceRange: ["192.0.2.255/32"], rejectStatusCode: 400}}
    strip-user: {headers: {customRequestHeaders: {X-KeyConnect-User: ""}}}
    gate: {forwardAuth: {address: "http://keyconnect-api:8000/internal/authz", authResponseHeaders: ["X-KeyConnect-User"]}}
    cap1m: {buffering: {maxRequestBodyBytes: 1048576}}
    cap32m: {buffering: {maxRequestBodyBytes: 33554432}}
  routers:
    dotseg:   {rule: "PathRegexp(`(^|/)\\.\\.?(/|$)`)", priority: 1000, middlewares: [deny404], service: noop@internal}
    dblslash: {rule: "PathRegexp(`//`)", priority: 960, middlewares: [deny404], service: noop@internal}
    encslash: {rule: "PathRegexp(`(?i)%2f`) && !PathPrefix(`/v1/models/`)", priority: 950, middlewares: [deny400], service: noop@internal}
    internal: {rule: "PathPrefix(`/internal/`) || Path(`/internal`)", priority: 900, middlewares: [deny404], service: noop@internal}
    inference: {rule: "Host(`kc.test`) && Method(`POST`) && (Path(`/v1/responses`) || Path(`/v1/chat/completions`) || Path(`/v1/messages`))", priority: 500, middlewares: [cap32m], service: litellm}
    v1other:  {rule: "Host(`kc.test`) && PathPrefix(`/v1/`)", priority: 100, middlewares: [deny404], service: noop@internal}
    main:     {rule: "Host(`kc.test`)", priority: 1, middlewares: [cap1m], service: api}
    gatewayhost: {rule: "Host(`gateway.kc.test`)", middlewares: [strip-user, gate], service: litellm}
```

The real example also needs these routers: `/v1/models*` and `count_tokens` to api, `/auth/admin*` deny, the LiteLLM management path list deny, `/auth/*` to Keycloak, the Keycloak admin host, and the gate sign-in exception `/api/web/auth/gate/*`. All of them use the same primitives.

## Consequences

- `rejectStatusCode` on `ipAllowList` is required; the minimum Traefik version for the example is the tested 3.8.0.
- Deviations 1–3 need a decision (task 1.3).

## Decision (task 1.3)

The contract was amended rather than putting the bundled Caddy behind this proxy. The amended rules are in this change's `edge-route-contract`, `server-configuration` and `web-security` deltas:
1. **Repeated slashes:** an edge either collapses them or refuses them with 404. It never forwards a path that was collapsed by decoding it.
2. **Client IP:** keyconnect-api takes the right-most `X-Forwarded-For` address that is neither the edge nor a trusted proxy. A replaced header and an appended chain give the same client IP.
3. **Logs:** edge logs must contain no query string and no credential header. Logging the path is optional.

With these rules, every contract rule has a native implementation in this proxy.
