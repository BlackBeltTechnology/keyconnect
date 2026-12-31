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
On the LiteLLM admin host, every request except `/api/web/auth/gate/*` SHALL first be checked by keyconnect-api `/internal/authz`. The edge MUST strip any client-sent `X-KeyConnect-User`. It MUST send the gate the request's real method in `X-Forwarded-Method` and its raw path and query in `X-Forwarded-Uri`, never client-sent values. It MUST refuse the request when the check fails or cannot be reached. The gate SHALL refuse a check without a method or URI. The gate SHALL let one request through without a session: `GET /litellm/.well-known/litellm-ui-config`, exactly as written, which LiteLLM's admin UI reads without cookies before anything else and which holds only addresses and on/off flags.

#### Scenario: No admin session
- **WHEN** a browser without an admin session opens the LiteLLM admin host
- **THEN** it is sent to the gate sign-in and LiteLLM receives nothing

#### Scenario: Forged user header
- **WHEN** a client sends `X-KeyConnect-User: admin` to the LiteLLM admin host without a session
- **THEN** the request is refused and LiteLLM receives nothing

#### Scenario: Auth service down
- **WHEN** keyconnect-api is unreachable and a request arrives on the LiteLLM admin host
- **THEN** the edge refuses it

#### Scenario: Forged method header
- **WHEN** a client sends `POST /key/generate` to the LiteLLM admin host with `X-Forwarded-Method: GET` and `X-Forwarded-Uri: /ui/`
- **THEN** the gate is asked about `POST /key/generate` and LiteLLM receives nothing

#### Scenario: LiteLLM's UI starts
- **WHEN** a signed-in admin opens the LiteLLM admin host and its UI reads `/litellm/.well-known/litellm-ui-config` without cookies
- **THEN** the answer is LiteLLM's and the admin site opens

#### Scenario: Neighbour of the open path
- **WHEN** a client without a session requests that path with a query, a trailing slash, an encoded letter or another method
- **THEN** the gate treats it like any other request without a session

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

### Requirement: Event stream passes through unbuffered
Every edge SHALL pass `/api/app/events` and `/api/public/stream-check` to the client as they are written, without
response buffering or compression, and SHALL keep them open for at least 10 minutes while data flows. The conformance
suite and `deploy.sh verify` SHALL check the edge with `/api/public/stream-check` (a deploy check has no user token).

#### Scenario: Desktop stream through the shipped edge
- **WHEN** the desktop app holds `/api/app/events` open through the shipped Caddy edge for 10 minutes
- **THEN** every 30-second heartbeat reaches the app as it is sent

### Requirement: Public stream check
keyconnect-api SHALL serve `GET /api/public/stream-check`: a public event stream that sends only comments, one every 2
seconds for 20 seconds, rate-limited to 6 per minute per address.

#### Scenario: Stream check carries nothing
- **WHEN** anyone opens `/api/public/stream-check` 7 times in a minute
- **THEN** the 7th gets 429, and no stream ever carries data other than comments

### Requirement: Event stream check through the edge
The edge check SHALL pass only when the first comment of `/api/public/stream-check` arrives within 5 seconds.

#### Scenario: Heartbeat arrives through the edge
- **WHEN** `deploy.sh verify` opens `/api/public/stream-check` through the edge
- **THEN** the first comment arrives within 5 seconds and comments keep arriving about every 2 seconds until the end

#### Scenario: Buffering proxy found
- **WHEN** an operator's proxy buffers responses and no comment arrives within 5 seconds
- **THEN** the check fails with "The event stream is buffered by a proxy: turn response buffering off for /api/app/events"

### Requirement: KeyConnect-owned LiteLLM writes refused on the admin host
On the LiteLLM admin host the gate SHALL refuse with 403 every write (any method but GET, HEAD, OPTIONS) to a LiteLLM route for data KeyConnect owns: keys, teams, users, budgets, deployments, SCIM, invitations, access groups and the UI and SSO settings (design D11 lists the paths). Reads sent as POST and the admin pause (`/model/update`) SHALL pass. Paths SHALL be matched after decoding and normalising.

#### Scenario: Key created in the LiteLLM admin site
- **WHEN** a seated admin presses "Create key" on LiteLLM's Virtual Keys page
- **THEN** `POST /key/generate` gets 403 from the gate and LiteLLM creates no key

#### Scenario: Encoded path
- **WHEN** a seated admin sends `POST /%6bey/generate`
- **THEN** the gate refuses it as `/key/generate`

#### Scenario: Admin pause still works
- **WHEN** a seated admin sets `kc_status: paused` on a deployment through `/model/update`
- **THEN** the request reaches LiteLLM and KeyConnect treats it as an admin disable

### Requirement: LiteLLM MCP only for admins
LiteLLM's MCP endpoints, including its MCP sign-in routes, SHALL be reachable only on the LiteLLM admin host behind
the gate; on `<domain>` every shipped edge answers 404 for them. The KeyConnect plugin SHALL refuse with 400, in every
dialect, an inference request with a `type: "mcp"` tool that LiteLLM would run itself; MCP tools run by the provider
pass.

#### Scenario: Member key on the main host
- **WHEN** a member calls `POST https://<domain>/mcp` with their API key
- **THEN** the edge answers 404 and LiteLLM receives nothing

#### Scenario: MCP sign-in route on the main host
- **WHEN** a client calls `POST https://<domain>/github/mcp`, `GET https://<domain>/mcp-rest/tools/list` or `POST https://<domain>/token`
- **THEN** the edge answers 404 and the conformance check `management-paths` reports any edge that does not

#### Scenario: MCP tool inside an inference request
- **WHEN** a member sends `POST https://<domain>/v1/responses` with a tool `{"type": "mcp", "server_url": "litellm_proxy"}`
- **THEN** the KeyConnect plugin answers 400 "MCP tools run by the gateway are for admins only" and no MCP tool is called

#### Scenario: Gateway MCP server named by address
- **WHEN** a member sends a tool `{"type": "mcp", "server_url": "litellm_proxy/mcp/github"}` or `{"type": "mcp", "server_url": "https://gateway.<domain>/mcp/github"}` in Chat Completions or Messages
- **THEN** the plugin answers 400 "MCP tools run by the gateway are for admins only"

#### Scenario: Provider-run MCP tool
- **WHEN** a member sends a tool `{"type": "mcp", "server_url": "https://mcp.example.com/sse"}`
- **THEN** the request is not refused by this rule

#### Scenario: Admin on the admin host
- **WHEN** a realm admin with a gate session opens LiteLLM's MCP page on `https://gateway.<domain>/`
- **THEN** the request reaches LiteLLM

### Requirement: Admin-host write policy lives in the gate
The admin-host write policy SHALL live in keyconnect-api `/internal/authz`, so every edge that calls the gate (bundled Caddy, Traefik, nginx, an operator's own proxy, a local install) enforces it without its own path list. Every refusal SHALL be logged and written as an `audit_events` row `gate.refused` (admin, method, path without the query string). The conformance suite SHALL check that a write on the LiteLLM admin host never reaches LiteLLM.

#### Scenario: Same policy under any edge
- **WHEN** the conformance suite runs against the bundled Caddy, the Traefik or the nginx edge, or an operator's own edge
- **THEN** a key write on the LiteLLM admin host never reaches LiteLLM
