# Spike: nginx as a KeyConnect edge (change modular-server-deployment, task 1.2)

## Question

Can nginx express every `edge-route-contract` rule natively?

## Setup

- **nginx:** `nginx:alpine` (mainline, stock modules incl. `auth_request` and `realip`).
- **Rest of the setup:** the same throwaway network, whoami upstreams, auth server and probe script as `edge-traefik.md`.

## Verdict

**PARTIAL.** nginx enforces every blocking rule and replaces `X-Forwarded-For` correctly. It differs from the contract in two places:

1. **`//` can be refused, not safely collapsed.** `merge_slashes on` collapses `//` for location matching. But the only way to *forward* the collapsed path is `proxy_pass http://up$uri`, and `$uri` is **decoded**. Proven: `/api/web/me%3Fadmin=1%23x` reached the upstream as `GET /api/web/me?admin=1#x`, an encoded `?` turned into a real query string. Forwarding must stay raw (`proxy_pass http://up;` without URI), so the upstream sees the original `//`. The safe rule is to refuse any `//` with 404, as with Traefik.
2. **The error log leaks the request line.** At `error_log … error`, an upstream failure logs `request: "GET /downloads/a?sig=ERRSIG2 HTTP/1.1", upstream: "http://…?sig=ERRSIG2"`. Headers are never logged. Only `error_log … crit` keeps the query out, and then upstream connection errors are not logged at all.

## Results per rule

| Contract rule | Result | How |
|---|---|---|
| Only 3 POST paths reach LiteLLM | ✅ | `location ~ ^/v1/(responses\|chat/completions\|messages)$` + `if ($request_method != POST) {return 404;}`; `location /v1/ {return 404;}` |
| Management paths 404 on main host | ✅ | `location ~ ^/(key\|model\|team\|user\|reload\|config\|global\|spend\|sso\|v3\|fallback\|onboarding)/ {return 404;}` + `/ui`, `/login`, `/v2/login`, `/auth/admin` |
| `/internal/*` 404 every host | ✅ | `location /internal/ {return 404;}` per server |
| Admin hosts behind auth, fail closed | ✅ | `auth_request` to an internal location; auth server down → **500**, upstream not called |
| Client `X-KeyConnect-User` stripped | ✅ | `auth_request_set $kcuser $upstream_http_x_keyconnect_user; proxy_set_header X-KeyConnect-User $kcuser;` overwrites any client value (forged → 401; admin → `real-admin`) |
| `//` collapsed | ⚠️ refuse only | see Verdict 1; `if ($request_uri ~ "^[^?]*//") {return 404;}` |
| `.`/`..` segments 404 | ✅ | `if ($request_uri ~ "^[^?]*/\.\.?(/\|\?\|$)") {return 404;}` (raw `$request_uri`) |
| `%2F` 400 except `/v1/models/` | ✅ | flag variable on `$request_uri ~* "^[^?]*%2f"`, cleared for `^/v1/models/`; model id reaches api raw |
| Body caps, 413, declared `Content-Length` | ✅ | `client_max_body_size` per location (1m default, 32m inference and count_tokens) |
| Client IP replaced | ✅ | `set_real_ip_from <trusted>; real_ip_header X-Forwarded-For; real_ip_recursive on;` then `proxy_set_header X-Forwarded-For $remote_addr;`, untrusted peer → its own address; trusted LB with `XFF: 203.0.113.7` → upstream gets exactly `203.0.113.7` |
| Access log: no query, no credentials | ✅ | custom `log_format` with `$uri` (path, no query) and no header variables |
| Error log: no query | ⚠️ | only with `error_log … crit` |

## Required details

- `resolver 127.0.0.11` (Docker DNS) is required when `proxy_pass` uses variables. Without it, requests answer 502.
- Upstream URLs must be configured without a URI part (`proxy_pass http://keyconnect-api:8000;`), never with `$uri`.

## Consequences

- Deviations 1–2 need a decision (task 1.3).

## Decision (task 1.3)

The contract was amended rather than putting the bundled Caddy behind this proxy. The amended rules are in this change's `edge-route-contract`, `server-configuration` and `web-security` deltas:
1. **Repeated slashes:** an edge either collapses them or refuses them with 404. It never forwards a path that was collapsed by decoding it.
2. **Client IP:** keyconnect-api takes the right-most `X-Forwarded-For` address that is neither the edge nor a trusted proxy. A replaced header and an appended chain give the same client IP.
3. **Logs:** edge logs must contain no query string and no credential header. Logging the path is optional.

With these rules, every contract rule has a native implementation in this proxy.
