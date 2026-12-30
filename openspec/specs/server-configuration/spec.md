# server-configuration Specification

## Purpose
Defines the settings the KeyConnect application images read, so every address, hostname, limit and trust decision comes from operator configuration and none is hard-coded.

## Requirements

### Requirement: No hard-coded service address
Every image SHALL read each address it calls (Postgres, both Redis instances, Keycloak, LiteLLM, keyconnect-api and the model cost map) from a setting. No image MUST fall back to a compose service name when the setting is missing.

#### Scenario: External database
- **WHEN** the keyconnect-api database URL setting points at `postgresql://kc@db.corp.internal:5432/keyconnect`
- **THEN** keyconnect-api connects there, and no host named `postgres` is resolved

#### Scenario: Missing address
- **WHEN** keyconnect-api starts without its LiteLLM URL setting
- **THEN** it exits non-zero at start and names the missing setting

### Requirement: Database connections come whole from the environment
KeyConnect SHALL NOT create, provision or back up databases. Every component SHALL take each database connection as one standard `postgresql://` URL setting and pass it on whole, including TLS parameters (`sslmode`, `sslrootcert`, `sslcert`, `sslkey`), so any Postgres the operator runs works. The docs SHALL list the databases, roles and grants the operator's Postgres must provide.

#### Scenario: Managed Postgres with TLS
- **WHEN** `KEYCONNECT_DATABASE_URL` is `postgresql://keyconnect:…@db.corp.internal:5432/keyconnect?sslmode=verify-full&sslrootcert=/certs/ca.pem`
- **THEN** keyconnect-api and its migration job both connect with TLS verified against that CA

#### Scenario: TLS required but not offered
- **WHEN** the URL has `sslmode=require` and the server does not offer TLS
- **THEN** keyconnect-api fails to connect with an error naming TLS, not a parameter error

#### Scenario: Databases on different servers
- **WHEN** the keyconnect, litellm and keycloak database URLs point at three different hosts
- **THEN** each component connects to its own host and no host is assumed from another URL

### Requirement: Readiness port is a setting
The LiteLLM plugin's readiness port SHALL be a setting with default `4001`. The edge health check and the plugin SHALL use the same setting.

#### Scenario: Custom readiness port
- **WHEN** the readiness port setting is `4101`
- **THEN** the plugin answers `/ready` on 4101 and nothing listens for readiness on 4001

### Requirement: Public URL separate from the edge listener
The public URL (scheme, host, optional port) SHALL be its own setting. Keycloak, LiteLLM, the web client, cookies and redirects use it. It is independent of the scheme and port the edge listens on.

#### Scenario: TLS ends at a front proxy
- **WHEN** the public URL is `https://kc.example.com` and the KeyConnect edge listens on plain HTTP behind the operator's TLS proxy
- **THEN** the issuer is `https://kc.example.com/auth/realms/keyconnect`, cookies are `Secure`, and a page load causes no redirect loop

### Requirement: Admin hostname is a setting
The LiteLLM admin hostname SHALL be a full-hostname setting with default `gateway.<domain>`. There SHALL be no Keycloak admin hostname setting.

#### Scenario: Custom admin hostnames
- **WHEN** the LiteLLM admin hostname setting is `llm-admin.corp.example`
- **THEN** the gate's admin origin uses that name and `gateway.<domain>` is not used

### Requirement: Trusted proxies configurable end to end
Trusted proxies SHALL be one setting: a list of CIDR ranges, default empty. keyconnect-api SHALL read `X-Forwarded-For` only when the TCP peer is the configured edge or in that list. It no longer trusts a fixed hostname. It SHALL take the client IP as the right-most address in the chain that is neither the edge nor in the list.

#### Scenario: Default trusts nobody
- **WHEN** the setting is empty and a client sends `X-Forwarded-For: 1.2.3.4`
- **THEN** rate limits and logs use the TCP peer address

#### Scenario: Operator's proxy trusted
- **WHEN** the setting is `10.20.0.0/16`, a request arrives from `10.20.0.5`, and the forwarded client is `203.0.113.7`
- **THEN** rate limits and logs use `203.0.113.7`

#### Scenario: Spoofed entry before a trusted chain
- **WHEN** the setting is `10.20.0.0/16` and the edge forwards `X-Forwarded-For: 1.2.3.4, 203.0.113.7, 10.20.0.5`
- **THEN** rate limits and logs use `203.0.113.7`

### Requirement: Limits and timing are settings
The request body caps (inference and `count_tokens` 32 MB, other routes 1 MB), the upstream timeouts and the edge health-check interval and timeout SHALL be settings. Today's values are the defaults.

#### Scenario: Smaller inference cap
- **WHEN** the inference body cap setting is `8MB` and a client posts a 10 MB `/v1/messages` body
- **THEN** the edge answers HTTP 413 and LiteLLM never receives the body

### Requirement: Old variables mapped
`KEYCONNECT_SCHEME`, `KEYCONNECT_HTTPS_PORT` and `KEYCONNECT_TLS_LOCAL_CERTS` SHALL keep working for one release. Each is mapped to its new setting, and `check` warns once per variable, naming the replacement. If both an old variable and its replacement are set, `check` MUST fail.

#### Scenario: Old variable alone
- **WHEN** only `KEYCONNECT_HTTPS_PORT=8443` is set
- **THEN** the public URL uses port 8443 and `check` prints a deprecation warning naming the public URL setting

#### Scenario: Old and new both set
- **WHEN** `KEYCONNECT_SCHEME=https` and the public URL setting are both set
- **THEN** `check` fails and names both

### Requirement: First admin email setting
`KEYCONNECT_FIRST_ADMIN_EMAIL` SHALL be an optional setting naming the email that becomes the first realm admin
(membership). Preflight SHALL warn when it is empty and no realm admin exists.

#### Scenario: Fresh install without the setting
- **WHEN** a fresh install starts without `KEYCONNECT_FIRST_ADMIN_EMAIL`
- **THEN** preflight warns "No admin yet: set KEYCONNECT_FIRST_ADMIN_EMAIL" and the stack starts
