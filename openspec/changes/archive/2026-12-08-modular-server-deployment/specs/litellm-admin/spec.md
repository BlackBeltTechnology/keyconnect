# Spec Delta

## MODIFIED Requirements

### Requirement: LiteLLM admin site runs unchanged on its own subdomain
The admin interface SHALL be LiteLLM's own admin site, unmodified. It is served on the LiteLLM admin hostname, a setting with default `gateway.<domain>` on the configurable KeyConnect domain. It SHALL show the KeyConnect logo for LiteLLM's light and dark theme and the KeyConnect favicon, set only through LiteLLM's configuration. The theme follows LiteLLM's own theme toggle (default light), not `prefers-color-scheme`, because an unchanged LiteLLM reads only its toggle.

#### Scenario: Admin site address and branding
- **WHEN** the domain is `keyconnect.example.com` and an admin opens `https://gateway.keyconnect.example.com`
- **THEN** LiteLLM's admin site loads with the KeyConnect logo and favicon
- **AND** the KeyConnect web client at `https://keyconnect.example.com` is unaffected

#### Scenario: Custom admin hostname
- **WHEN** the LiteLLM admin hostname setting is `llm-admin.corp.example`
- **THEN** LiteLLM's admin site is served at `https://llm-admin.corp.example` behind the auth gate

#### Scenario: Dark theme logo
- **WHEN** an admin switches LiteLLM's theme toggle to dark
- **THEN** the visible logo is the KeyConnect dark logo

### Requirement: Three hosts
The edge SHALL serve three hosts:
- `<domain>`: web client, `/api`, `/auth`, `/v1`;
- the LiteLLM admin host (default `gateway.<domain>`): the LiteLLM admin site;
- the Keycloak admin host (default `kcadmin.<domain>`): the Keycloak admin console.

The edge's path matchers SHALL be segment-exact (for example `/api/*`), whatever proxy implements the edge.

#### Scenario: Keycloak admin console only on its host
- **WHEN** a browser requests `https://keyconnect.example.com/auth/admin/`
- **THEN** the edge blocks it
- **AND** the Keycloak admin console is reachable only at `https://kcadmin.keyconnect.example.com`

#### Scenario: Segment-exact matcher
- **WHEN** a client requests `https://keyconnect.example.com/apix/status`
- **THEN** the request is not handled by the `/api/*` route

### Requirement: Auth gate only on the admin hosts
The edge's auth check against keyconnect-api `/internal/authz` SHALL apply only to the LiteLLM admin host and the Keycloak admin host. On `<domain>`, `/v1` MUST NOT pass through keyconnect-api except `GET /v1/models` and `GET /v1/models/{id}`; model requests are authenticated by LiteLLM virtual keys. Route classes for `<domain>` are defined by `web-security`.

#### Scenario: Inference while keyconnect-api is down
- **WHEN** keyconnect-api is stopped and a client sends `POST /v1/responses` with a valid API key to `<domain>`
- **THEN** the request reaches LiteLLM without a call to `/internal/authz`

### Requirement: Internal paths not exposed
Paths under `/internal/*` SHALL be reachable only on the deployment's internal network. The edge MUST answer HTTP 404 for `/internal/*` on every public host.

#### Scenario: External call to the authz endpoint
- **WHEN** a client sends `GET https://keyconnect.example.com/internal/authz` with crafted forwarding headers
- **THEN** the edge answers HTTP 404 and keyconnect-api never receives it

### Requirement: Trusted proxies are an operator setting
Trusted proxies SHALL be one operator setting with default none, used by both the edge and keyconnect-api. With the default, the client IP MUST be the edge's TCP peer address.

#### Scenario: Spoofed forwarding header
- **WHEN** trusted proxies is unset and a client sends `X-Forwarded-For: 10.0.0.1` from address 203.0.113.7
- **THEN** keyconnect-api treats 203.0.113.7 as the client IP

### Requirement: Break-glass and bootstrap access
The first Keycloak admin SHALL be created with `kc.sh bootstrap-admin`. For break-glass, the LiteLLM UI SHALL NOT be published. It is reached with the master key from inside the deployment's internal network, for example by `docker compose exec` or an SSH tunnel. Only the edge's entry points, as the setup publishes them, SHALL be reachable from outside. Both procedures SHALL be documented in `docs/deploy.md`.

#### Scenario: Keycloak unavailable
- **WHEN** Keycloak is down and an operator opens an SSH tunnel to the LiteLLM container on the internal network
- **THEN** the operator can sign in to the LiteLLM UI with the master key through the tunnel

#### Scenario: Published ports
- **WHEN** the published ports of the running stack are listed
- **THEN** only the edge's ports are published and no LiteLLM port is

### Requirement: Management paths blocked on the main host
On `<domain>` only the `/v1` allowlist defined by `gateway-runtime` SHALL reach LiteLLM. Every LiteLLM management path (such as `/key/*`, `/model/*`, `/team/*`, `/user/*`, `/reload/*`, `/config/*`, `/global/*` and `/spend/*`) MUST be blocked there. It is allowed on the LiteLLM admin host only for an admin session. keyconnect-api SHALL reach LiteLLM management only on the deployment's internal network.

#### Scenario: Management call on the main host
- **WHEN** a client sends `POST https://keyconnect.example.com/key/generate` with any credential
- **THEN** the edge blocks it and LiteLLM never receives it

#### Scenario: Management call without an admin session
- **WHEN** a client sends `GET https://gateway.keyconnect.example.com/model/info` with only a virtual key
- **THEN** the auth gate refuses it
