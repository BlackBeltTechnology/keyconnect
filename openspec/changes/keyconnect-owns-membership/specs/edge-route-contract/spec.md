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
