# deployment-examples Specification

## Purpose
Gives operators a tested, copy-ready example for every deployment type. Since KeyConnect ships no modules or setups, the docs are where an operator starts.

## Requirements

### Requirement: Example for every deployment type
`docs/deploy/examples/` SHALL contain one example for each of these types:
- **Edge:** `single-host`, `own-certs`, `behind-traefik`, `behind-caddy`, `behind-load-balancer`, `traefik-edge`, `caddy-edge-import`, `nginx-edge`.
- **Data and identity:** `external-postgres`, `external-redis`, `external-keycloak`, `all-external`.
- **Scale and environments:** `litellm-replicas`, `no-backup`, `staging`, `test`.

#### Scenario: Example set complete
- **WHEN** the docs of a release are checked
- **THEN** each listed type has its example directory

### Requirement: Example contents
Each example SHALL contain:
- copy-ready modules and a setup file;
- a page saying when to use it;
- a Mermaid diagram of the request path and components;
- every setting the operator must fill in;
- any proxy configuration it needs.

Placeholders MUST be marked, and secrets MUST NOT appear.

#### Scenario: Traefik example
- **WHEN** an operator opens the `behind-traefik` example
- **THEN** it shows the Traefik router and service configuration, the shared network setting, TLS off at the KeyConnect edge and the trusted-proxies value, and its diagram shows Traefik in front of the KeyConnect edge

#### Scenario: No secret in an example
- **WHEN** the example files are scanned for secrets
- **THEN** only marked placeholders are found

### Requirement: Examples index
`docs/deploy/examples/` SHALL have an index that helps an operator choose an example by their infrastructure:
- existing proxy or not;
- who terminates TLS;
- which data and identity services are managed elsewhere.

#### Scenario: Existing Traefik
- **WHEN** an operator follows the index with "Traefik already on 443, TLS at Traefik"
- **THEN** it leads to `behind-traefik` or `traefik-edge` and says how they differ

### Requirement: Examples tested before release
CI SHALL deploy every example with the deployment script and run `verify` on it. A release MUST NOT be published while any example fails.

#### Scenario: Broken example
- **WHEN** a change makes the `nginx-edge` example fail `verify`
- **THEN** CI fails and the release is not published

### Requirement: Every edge style has an example
Each way of providing the edge that the docs describe SHALL have an example that CI deploys and verifies: bundled Caddy, Caddy import, Traefik and nginx. Each external-service option SHALL also have one.

#### Scenario: New edge style documented
- **WHEN** the docs add HAProxy as a supported edge style
- **THEN** a `haproxy-edge` example exists and CI deploys and verifies it
