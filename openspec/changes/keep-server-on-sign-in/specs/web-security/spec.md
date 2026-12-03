# Spec Delta

## ADDED Requirements

### Requirement: Being local is never trust
No route SHALL grant access, skip authentication or relax a check because a request appears to come from the local machine: neither the `Host` header (`localhost`, `127.0.0.1`, `[::1]`), nor `X-Forwarded-For`, `X-Real-IP` or `Forwarded` naming a loopback address, nor the TCP peer being a loopback or container address. Every route keeps the credential its route class requires ("Every route belongs to exactly one route class").

#### Scenario: Host header says localhost
- **WHEN** a client without a key sends `POST /v1/chat/completions` with `Host: localhost`
- **THEN** the request is refused with 401 and nothing is forwarded to a provider

#### Scenario: Forwarded header says loopback
- **WHEN** a client without a desktop token sends `GET /api/app/me` with `X-Forwarded-For: 127.0.0.1` and `X-Real-IP: 127.0.0.1`
- **THEN** the request is refused with 401

#### Scenario: Admin host from loopback
- **WHEN** a request without an admin session reaches the LiteLLM admin host with `X-Forwarded-Host: localhost` and `X-Forwarded-For: 127.0.0.1`
- **THEN** it gets the same answer as the same request without these headers, and reaches no admin page
