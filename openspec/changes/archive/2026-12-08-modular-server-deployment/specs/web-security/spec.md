# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Caddy forward_auth gates the admin hosts`
- TO: `### Requirement: Edge auth gate guards the admin hosts`

- FROM: `### Requirement: Client IP comes from Caddy`
- TO: `### Requirement: Client IP comes from the edge`

## MODIFIED Requirements

### Requirement: Every route belongs to exactly one route class
Each route SHALL belong to exactly one of these classes:
- OIDC login `/api/web/auth/*` (login transaction cookie);
- browser `/api/web/*` other paths;
- desktop `/api/app/*`;
- model `/v1/*`;
- public (incl. static web client assets);
- logout token `/api/keycloak/backchannel-logout`;
- internal `/internal/*`;
- signed-URL downloads `/downloads/*`.

API requests without valid credentials for their class SHALL get 401. `/api/events` SHALL NOT exist. The edge's path matchers SHALL be segment-exact (`/api/*`), whatever proxy implements the edge.

#### Scenario: Web page path is not an API route
- **WHEN** a signed-in browser opens `/api-access`
- **THEN** the web client API access page is served and no `/api/*` route rule applies

#### Scenario: Session cookie on a desktop route
- **WHEN** a browser calls `GET /api/app/accounts` with only a session cookie
- **THEN** the response is 401

#### Scenario: Sign-in callback without a session
- **WHEN** Keycloak redirects a browser that has only the `__Host-kc-login` cookie to `/api/web/auth/callback`
- **THEN** the callback is handled in the OIDC login class and no session cookie or CSRF token is required

#### Scenario: Old event path
- **WHEN** a client calls `GET /api/events`
- **THEN** the response is 404

### Requirement: Model routes use an API key and bypass keyconnect-api
`/v1/*` routes SHALL authenticate with an API key, checked by LiteLLM, or by keyconnect-api through LiteLLM for its routes.
- **To LiteLLM:** the edge SHALL forward only the three allowlisted POST `/v1` inference paths, without the admin auth gate.
- **To keyconnect-api:** `POST /v1/messages/count_tokens`, `GET /v1/models` and `GET /v1/models/{id}`.
- **Everything else:** every other `/v1` path or method SHALL get 404 (see gateway-runtime for the allowlist).

#### Scenario: Inference does not pass through keyconnect-api
- **WHEN** a client sends `POST /v1/responses` with a valid API key
- **THEN** the edge forwards it to LiteLLM and keyconnect-api receives no call for it

#### Scenario: Model list goes to keyconnect-api
- **WHEN** a client sends `GET /v1/models` with a valid API key
- **THEN** keyconnect-api answers it

#### Scenario: Unlisted model path
- **WHEN** a client sends `POST /v1/files` with a valid API key
- **THEN** the edge answers 404 and LiteLLM receives no call

### Requirement: Encoded slashes are accepted only in model ids
The edge SHALL accept `%2F` only inside `/v1/models/{id}`, decoding it to `/`. On every other path a request with an encoded slash SHALL be rejected before routing.

#### Scenario: Encoded model id
- **WHEN** a client sends `GET /v1/models/anthropic%2Fclaude-sonnet-4-5` with a valid API key
- **THEN** keyconnect-api answers for model `anthropic/claude-sonnet-4-5`

#### Scenario: Encoded slash elsewhere
- **WHEN** a client requests `/api/web/accounts%2Fx`
- **THEN** the edge rejects the request with 400 and keyconnect-api receives no call

### Requirement: Internal routes are unreachable from outside
Routes under `/internal/*` SHALL be reachable only on the deployment's internal network. The edge SHALL answer 404 for them on every host.

#### Scenario: Auth gate probed from the internet
- **WHEN** a client requests `https://<domain>/internal/authz`
- **THEN** the edge answers 404 and keyconnect-api receives no call

### Requirement: Edge auth gate guards the admin hosts
The edge SHALL send every request on the LiteLLM admin host and the Keycloak admin host through an auth check against keyconnect-api `/internal/authz`, and apply it on no other host. It works like Caddy's `forward_auth`, whatever proxy implements the edge. The admin hostnames are settings, with defaults `gateway.<domain>` and `kcadmin.<domain>`.

Hosts SHALL serve:
- `<domain>`: the web client, `/api`, `/auth` and `/v1`;
- the LiteLLM admin host: the LiteLLM admin site;
- the Keycloak admin host: the Keycloak admin console.

`/auth/admin` SHALL be blocked on `<domain>`.

#### Scenario: Keycloak admin console blocked on the main host
- **WHEN** anyone requests `https://<domain>/auth/admin/master/console`
- **THEN** the request is refused with 404 and never reaches Keycloak

#### Scenario: Admin console on its own host
- **WHEN** an admin with a valid admin-host session opens `https://kcadmin.<domain>/`
- **THEN** the Keycloak admin console is served and the admin manages people and groups through the `keyconnect-admin` composite role (see identity)

#### Scenario: Gate on any edge
- **WHEN** the edge is the operator's Traefik and a browser without an admin session opens the LiteLLM admin host
- **THEN** keyconnect-api `/internal/authz` refuses and LiteLLM receives nothing

### Requirement: Client IP comes from the edge
Trusted proxies SHALL be one operator setting with default none. The edge and keyconnect-api both use it.
- **Edge:** SHALL remove any `X-Forwarded-For` from a peer outside the trusted ranges. It forwards either the client IP alone or the trusted chain with the trusted peer appended.
- **keyconnect-api:** SHALL read that header only from the edge or from a peer in the trusted ranges, taking the right-most address that is neither. It SHALL NOT trust a fixed hostname.

The client IP SHALL be used for logs and for rate limits on routes without a signed-in user.

#### Scenario: Spoofed forwarded header
- **WHEN** a client with the default setting sends `X-Forwarded-For: 1.2.3.4`
- **THEN** rate limits and logs use the client's actual remote address

#### Scenario: Operator sets a trusted proxy
- **WHEN** the operator sets trusted proxies to the load balancer's range and a request arrives through it
- **THEN** the client IP is taken from the forwarded header the load balancer set

#### Scenario: Operator's Traefik in front
- **WHEN** the operator's Traefik forwards to the KeyConnect edge and its range is in trusted proxies
- **THEN** two clients behind Traefik are rate-limited separately by their own addresses

### Requirement: Break-glass and bootstrap access are documented
`docs/deploy.md` SHALL document two break-glass steps:
- creating the first admin with `kc.sh bootstrap-admin`;
- reaching the LiteLLM UI with the master key from inside the deployment's internal network, for example by `docker compose exec` or an SSH tunnel.

The LiteLLM UI SHALL NOT be published on any host port. Only the edge's entry points, as the setup publishes them, SHALL be reachable from outside.

#### Scenario: Gate down
- **WHEN** keyconnect-api is down and an operator follows the break-glass steps in `docs/deploy.md`
- **THEN** the operator reaches the LiteLLM UI through an SSH tunnel into the internal network

#### Scenario: Only web ports published
- **WHEN** the published ports of the running stack are listed
- **THEN** only the edge's ports are published and no LiteLLM port is among them

### Requirement: Logs contain no content or secrets
No service log SHALL contain prompts, completions, OAuth or session tokens, API keys or the LiteLLM master key. The edge's access and error logs SHALL redact query strings and credential headers, whatever proxy implements the edge. LiteLLM SHALL run with `store_prompts_in_spend_logs: false` and no verbose body logging. A log-scrubbing test SHALL gate releases and run in `verify`.

#### Scenario: Log-scrubbing test
- **WHEN** the release test sends a request containing the marker prompt "kc-canary-7731" with a known API key and then searches all service logs
- **THEN** neither the marker, the completion, the API key nor the master key appears in any log

#### Scenario: Query string redacted
- **WHEN** a user downloads an installer through a signed URL
- **THEN** no edge log line contains the signature or other query values

#### Scenario: Spend logs hold no prompts
- **WHEN** a model request completes
- **THEN** the LiteLLM spend log row for it has no prompt or response content
