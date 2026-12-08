# edge-route-contract Specification

## Purpose
Defines the security rules every KeyConnect edge must enforce, whatever proxy implements it, and the conformance suite that proves an edge meets them.

## Requirements

### Requirement: Only inference reaches LiteLLM on the main host
On the main host, the edge SHALL forward to LiteLLM only `POST /v1/responses`, `POST /v1/chat/completions` and `POST /v1/messages`. `GET /v1/models*` and `POST /v1/messages/count_tokens` go to keyconnect-api. Every other `/v1/*` request MUST get HTTP 404.

#### Scenario: Other v1 path
- **WHEN** a client sends `POST https://<domain>/v1/embeddings`
- **THEN** the edge answers 404 and no upstream receives the request

#### Scenario: Inference allowed
- **WHEN** a client sends `POST https://<domain>/v1/messages` with a valid key
- **THEN** the request reaches LiteLLM

### Requirement: Management paths blocked on the main host
On the main host, the edge MUST answer HTTP 404 for LiteLLM management and UI paths (`/key/*`, `/model/*`, `/team/*`, `/user/*`, `/spend/*`, `/config/*`, `/global/*`, `/reload/*`, `/sso/*`, `/ui`, `/login`, `/v2/login`, `/v3/*`, `/fallback/*`, `/onboarding/*`) and for `/auth/admin*`.

#### Scenario: Key generation from outside
- **WHEN** a client sends `POST https://<domain>/key/generate` with the LiteLLM master key
- **THEN** the edge answers 404 and LiteLLM receives nothing

### Requirement: Internal paths unreachable
On every host, the edge MUST answer HTTP 404 for `/internal/*`.

#### Scenario: Internal path on an admin host
- **WHEN** a client requests `https://<litellm-admin-host>/internal/authz`
- **THEN** the edge answers 404

### Requirement: Admin hosts behind the auth gate
On the LiteLLM and Keycloak admin hosts, every request except `/api/web/auth/gate/*` SHALL first be checked by keyconnect-api `/internal/authz`. The edge MUST strip any client-sent `X-KeyConnect-User`. It MUST refuse the request when the check fails or cannot be reached.

#### Scenario: No admin session
- **WHEN** a browser without an admin session opens the LiteLLM admin host
- **THEN** it is sent to the gate sign-in and LiteLLM receives nothing

#### Scenario: Forged user header
- **WHEN** a client sends `X-KeyConnect-User: admin` to the Keycloak admin host without a session
- **THEN** the request is refused and Keycloak receives nothing

#### Scenario: Auth service down
- **WHEN** keyconnect-api is unreachable and a request arrives on an admin host
- **THEN** the edge refuses it

### Requirement: Path cleaning before routing
For a path with repeated slashes, the edge SHALL either collapse them before matching and in what it forwards, or answer HTTP 404. It MUST NOT forward the path with the slashes collapsed by decoding it. It MUST answer HTTP 404 for literal `.` or `..` path segments. It MUST answer HTTP 400 for an encoded slash (`%2F`) anywhere except under `/v1/models/`.

#### Scenario: Double slash
- **WHEN** a client requests `https://<domain>/auth//admin/master/console/`
- **THEN** the edge answers 404

#### Scenario: Double slash on an allowed path
- **WHEN** a client requests `https://<domain>/api//web/me`
- **THEN** the edge either forwards `/api/web/me` or answers 404, and no upstream sees `//`

#### Scenario: Encoded characters stay encoded
- **WHEN** a client requests `https://<domain>/api/web/me%3Fadmin=1`
- **THEN** no upstream receives a query string `admin=1`

#### Scenario: Dot segment
- **WHEN** a client requests `https://<domain>/auth/realms/../admin/`
- **THEN** the edge answers 404 and no upstream sees the request

#### Scenario: Encoded slash outside model ids
- **WHEN** a client requests `https://<domain>/auth%2Fadmin/`
- **THEN** the edge answers 400

### Requirement: Body caps at the edge
The edge SHALL refuse with HTTP 413 a body above the configured cap before any upstream receives it. A declared `Content-Length` above the cap MUST be refused at once.

#### Scenario: Oversized API body
- **WHEN** a client posts a 2 MB body to `/api/web/keys` with the default 1 MB cap
- **THEN** the edge answers 413 and keyconnect-api receives nothing

#### Scenario: Oversized body to Keycloak or an admin host
- **WHEN** a client declares a 2 MB `Content-Length` on `/auth/realms/keyconnect/protocol/openid-connect/token` or on an admin host, with the default 1 MB cap
- **THEN** the edge answers 413 at once and neither Keycloak nor the admin upstream receives the body

### Requirement: Client IP set by the edge
The edge SHALL determine the client IP from the TCP peer, or from the forwarded header only when the peer is in the trusted-proxies setting. It MUST remove any `X-Forwarded-For` sent by a peer outside the trusted ranges. It SHALL forward either only the client IP, or the trusted chain with the trusted peer's address appended.

#### Scenario: Spoofed header
- **WHEN** a client outside the trusted ranges sends `X-Forwarded-For: 1.2.3.4`
- **THEN** keyconnect-api derives the client's real address, not `1.2.3.4`

#### Scenario: Appended chain from a trusted load balancer
- **WHEN** the load balancer at `10.20.0.5` is trusted, sends `X-Forwarded-For: 203.0.113.7`, and the edge forwards `X-Forwarded-For: 203.0.113.7, 10.20.0.5`
- **THEN** keyconnect-api derives `203.0.113.7`

### Requirement: Edge logs redact secrets
The edge's access and error logs MUST NOT contain query strings, request `Authorization`, `Proxy-Authorization`, `Cookie`, API-key headers, `X-Keyconnect-Signature`, `X-Csrf-Token` or `Referer`, or response `Set-Cookie` or `Location`. Logging the request path is optional.

#### Scenario: Signed download logged
- **WHEN** a user downloads `/downloads/0.9.0/app.dmg?sig=abc123&exp=1700000000`
- **THEN** no edge log line contains `sig=abc123`

#### Scenario: Upstream failure logged
- **WHEN** an upstream fails for a request with `Authorization: Bearer sk-kc-123`
- **THEN** no edge log line contains `sk-kc-123`

### Requirement: Only edge ports published
LiteLLM's port, the readiness port, keyconnect-api, Keycloak, Postgres and Redis MUST NOT be reachable from outside the deployment's internal network. The only external entry is the edge.

#### Scenario: Direct LiteLLM access
- **WHEN** `verify` probes the LiteLLM and readiness ports on the host's public addresses
- **THEN** no connection succeeds

### Requirement: Conformance suite against any base URL
The conformance suite SHALL take the public URL and admin hostnames as input and test every rule in this capability. It reports each rule as passed or failed, with the failing request. It MUST NOT need access to the edge's configuration. It reads edge logs only through the log source the edge module declares.

#### Scenario: Operator's own nginx
- **WHEN** the suite runs against an nginx edge the operator wrote
- **THEN** it reports each rule's result, and passes only when all rules hold
