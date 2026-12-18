# Spec Delta

## MODIFIED Requirements

### Requirement: Admin hosts behind the auth gate
On the LiteLLM admin host, every request except `/api/web/auth/gate/*` SHALL first be checked by keyconnect-api `/internal/authz`. The edge MUST strip any client-sent `X-KeyConnect-User`. It MUST send the gate the request's real method in `X-Forwarded-Method` and its raw path and query in `X-Forwarded-Uri`, never client-sent values. It MUST refuse the request when the check fails or cannot be reached. The gate SHALL refuse a check without a method or URI.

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

## ADDED Requirements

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
