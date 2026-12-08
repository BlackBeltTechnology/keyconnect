# Spec Delta

## MODIFIED Requirements

### Requirement: One Docker Compose stack
KeyConnect SHALL be deployed from its released images by the deployment script, running the modules named in the operator's setup, with a pinned `KEYCONNECT_VERSION`.
- **Application services:** `litellm` (with the plugin), `keyconnect-api` and an edge.
- **Bundled or external, per the setup:** `keycloak` (KeyConnect login theme and `keyconnect-events` listener pre-built), `postgres`, `redis` (LiteLLM), `redis-kc` (KeyConnect ledger).
- **Optional:** `backup`.
- **One-shot jobs:** `migrate`, `model-map-init`, `realm-sync`, `installers-init`.

Host, domain and every service address SHALL be settings. Nothing ships with a fixed domain or a fixed stack.

#### Scenario: Fresh deployment
- **WHEN** an operator copies the `single-host` example, fills in its settings and runs the deployment script's `up`
- **THEN** the edge, `litellm`, `keyconnect-api`, `keycloak`, `postgres`, `redis`, `redis-kc` and `backup` run healthy at the version set in `KEYCONNECT_VERSION`
- **AND** `migrate`, `model-map-init`, `realm-sync` and `installers-init` have exited with code 0

#### Scenario: Operator-chosen domain
- **WHEN** the operator sets the domain to `keyconnect.example.com`
- **THEN** the stack serves KeyConnect at `https://keyconnect.example.com` without rebuilding any image

#### Scenario: Managed data services
- **WHEN** the setup points Postgres and both Redis instances at external URLs
- **THEN** no `postgres`, `redis` or `redis-kc` container runs and every service uses the external URLs

#### Scenario: No metrics tool in the stack
- **WHEN** the `single-host` example is inspected
- **THEN** it defines no service other than the services and one-shot jobs listed above

### Requirement: Three hosts with TLS
The edge SHALL serve three hosts over TLS:
- `<domain>`: web client, `/api`, `/auth`, `/v1`.
- The LiteLLM admin host (see litellm-admin).
- The Keycloak admin host.

The two admin hostnames are settings, with defaults `gateway.<domain>` and `kcadmin.<domain>`. Certificates SHALL come from the source the setup chooses:
- automatic ACME;
- operator-supplied files;
- an internal CA;
- a front proxy that terminates TLS.

On `<domain>` the path `/auth/admin` MUST be blocked.

#### Scenario: Keycloak admin console only on its host
- **WHEN** a client requests `https://<domain>/auth/admin/master/console/`
- **THEN** the edge answers HTTP 404 and the request does not reach Keycloak

#### Scenario: Doubled slash does not bypass the block
- **WHEN** a client requests `https://<domain>/auth//admin/master/console/`
- **THEN** the edge answers HTTP 404 and the request does not reach Keycloak

#### Scenario: Certificates for every host
- **WHEN** the `single-host` example starts with domain `keyconnect.example.com`
- **THEN** `keyconnect.example.com`, `gateway.keyconnect.example.com` and `kcadmin.keyconnect.example.com` are served over valid TLS

#### Scenario: TLS at the operator's proxy
- **WHEN** the setup's front proxy terminates TLS for all three hosts and forwards plain HTTP to the KeyConnect edge
- **THEN** all three hosts are served over the operator's certificates and the KeyConnect edge requests no certificate

### Requirement: Keycloak hostname topology
Keycloak SHALL run with:
- `KC_HTTP_RELATIVE_PATH=/auth`;
- the public URL's host as its hostname;
- the Keycloak admin hostname setting (default `kcadmin.<domain>`) set through `KC_HOSTNAME_ADMIN`.

The edge SHALL clean each request path before matching routes (collapse `//` or refuse it with 404; refuse `.`/`..` segments with 404) and MUST block `/auth/admin` on `<domain>`. Encoded slashes (`%2F`) MUST be rejected everywhere except inside `/v1/models/{id}`, where `%2F` is decoded to `/`.

#### Scenario: Keycloak URLs
- **WHEN** the stack runs with domain `keyconnect.example.com`, default admin hostname and realm `keyconnect`
- **THEN** the issuer is `https://keyconnect.example.com/auth/realms/keyconnect` and the admin console links point at `https://kcadmin.keyconnect.example.com`

#### Scenario: Custom admin hostname
- **WHEN** the Keycloak admin hostname setting is `sso-admin.corp.example`
- **THEN** the admin console links point at `https://sso-admin.corp.example`

#### Scenario: Dot segments do not bypass the block
- **WHEN** a client requests `https://<domain>/auth/realms/../admin/master/console/`
- **THEN** the edge answers HTTP 404 and the request does not reach Keycloak

#### Scenario: Encoded slash does not bypass the block
- **WHEN** a client requests `https://<domain>/auth%2Fadmin/master/console/`
- **THEN** the edge refuses the request and it does not reach Keycloak

#### Scenario: Encoded slash in a model id
- **WHEN** a client requests `GET https://<domain>/v1/models/anthropic%2Fclaude-sonnet-4-5`
- **THEN** keyconnect-api answers for the model id `anthropic/claude-sonnet-4-5`

### Requirement: Break-glass and first admin
`docs/deploy.md` SHALL document two break-glass steps:
- creating the first admin with `kc.sh bootstrap-admin`;
- reaching the LiteLLM UI with the master key from inside the deployment's internal network, for example by `docker compose exec` or an SSH tunnel.

The LiteLLM UI port MUST NOT be published on any host interface. Only the edge's entry points, as the setup publishes them, are reachable from outside.

#### Scenario: Internal LiteLLM UI port
- **WHEN** the published ports of the running stack are listed
- **THEN** only the edge's ports are published and the LiteLLM UI port is reachable only inside the internal network

#### Scenario: No host ports behind a front proxy
- **WHEN** the setup puts the KeyConnect edge on the operator's proxy network and publishes nothing
- **THEN** no KeyConnect container publishes a host port

### Requirement: Path routing on the main host
On `<domain>` the edge SHALL route as follows:
- `POST` `/v1/responses`, `/v1/chat/completions` and `/v1/messages` to LiteLLM;
- `POST /v1/messages/count_tokens`, `GET /v1/models` and `GET /v1/models/{id}` to keyconnect-api;
- every other `/v1` path or method to HTTP 404;
- `/auth/*` to Keycloak;
- `/internal/*` to HTTP 404;
- every other path to keyconnect-api.

Matchers MUST be segment-exact (`/api/*`). These rules belong to the edge route contract and hold for any edge implementation.

#### Scenario: Model list goes to keyconnect-api
- **WHEN** a client requests `GET https://<domain>/v1/models` and `GET https://<domain>/v1/models/anthropic/claude-sonnet-4-5`
- **THEN** both are answered by keyconnect-api

#### Scenario: Inference goes to LiteLLM
- **WHEN** a client requests `POST https://<domain>/v1/responses`
- **THEN** it is answered by LiteLLM without passing through keyconnect-api

#### Scenario: Other v1 path refused
- **WHEN** a client requests `GET https://<domain>/v1/model/info` or `POST https://<domain>/v1/files`
- **THEN** the edge answers HTTP 404 and the request does not reach LiteLLM

#### Scenario: Internal path refused
- **WHEN** a client requests `POST https://<domain>/internal/keycloak-events`
- **THEN** the edge answers HTTP 404 and the request does not reach keyconnect-api

#### Scenario: Segment-exact API matcher
- **WHEN** a signed-in user requests `https://<domain>/api-access`
- **THEN** keyconnect-api answers with the web client's API access page, not an `/api/*` API response

#### Scenario: Metrics pages go to keyconnect-api
- **WHEN** a signed-in user requests `https://<domain>/metrics/cost`
- **THEN** keyconnect-api answers with the web client

### Requirement: Management paths blocked on the main host
LiteLLM management paths (`/key/*`, `/model/*`, `/team/*`, `/user/*`, `/reload/*`, `/config/*`, `/global/*`, `/spend/*` and every other non-inference path) SHALL never reach LiteLLM from `<domain>`. keyconnect-api MUST reach LiteLLM management only on the deployment's internal network, at the LiteLLM address setting.

#### Scenario: Key management from outside
- **WHEN** a client requests `POST https://<domain>/key/generate` with a valid API key
- **THEN** the answer is HTTP 404 and the request does not reach LiteLLM

### Requirement: Auth gate on admin hosts
The edge SHALL apply its auth check against keyconnect-api `/internal/authz` only to the LiteLLM admin host and the Keycloak admin host (defaults `gateway.<domain>` and `kcadmin.<domain>`). The gate allows a request only when all of these hold:
- it carries that host's session from OIDC client `kc-gate`;
- the user is a `keyconnect-admin`;
- the `acr` proves a second factor;
- the user signed in within 12 hours (`max_age`).

LiteLLM UI password, virtual key and master key login MUST be blocked at the gate.

#### Scenario: Member opens the gateway host
- **WHEN** a signed-in member without `keyconnect-admin` opens `https://gateway.<domain>/ui`
- **THEN** the auth gate refuses with HTTP 403 and the request does not reach LiteLLM

#### Scenario: Admin management call
- **WHEN** an admin with a valid `gateway.<domain>` session requests `GET https://gateway.<domain>/key/list`
- **THEN** the request reaches LiteLLM

#### Scenario: LiteLLM UI signs in with SSO
- **WHEN** an admin passes the gate and opens `https://gateway.<domain>/ui`
- **THEN** LiteLLM's UI signs in through its own SSO with Keycloak client `litellm-admin` without asking for a password again

#### Scenario: Admin without second factor
- **WHEN** an admin whose token `acr` shows no second factor requests `https://gateway.<domain>/ui`
- **THEN** the gate refuses and Keycloak asks the admin to enrol a second factor

### Requirement: Deploy after release
Deployment SHALL follow the release: a deploy workflow SHALL run after every successful release run, and on demand for a chosen version (default the newest release), in the protected GitHub environment `production`. It SHALL verify the cosign signature of every release image by digest before deploying. Until the Hetzner cluster rollout is configured, it reports "Deploy to Hetzner: not configured (TODO)". That rollout is: pull by digest, the deployment script's `upgrade` per node with the deployment repository's own setup, health check and `verify`, rollback.

#### Scenario: Release succeeded
- **WHEN** the release run for 0.9.0 succeeds
- **THEN** the deploy workflow starts in environment `production`, verifies the five 0.9.0 images' signatures and reports that the Hetzner deploy is not configured

#### Scenario: Release failed
- **WHEN** the release run for 0.9.0 fails
- **THEN** no deploy runs

### Requirement: Operator updates by version bump
The operator SHALL update by changing `KEYCONNECT_VERSION` and running the deployment script's `upgrade` with their setup, the documented upgrade command. The version can be changed by a Renovate pull request in their deployment repository or by hand. `upgrade` verifies cosign signatures, takes a backup, pulls, restarts and runs `verify`. KeyConnect has no admin updates page.

#### Scenario: New version applied
- **WHEN** `KEYCONNECT_VERSION` is changed to 0.9.1 and the deployment script's `upgrade` runs
- **THEN** a new backup exists, every service runs the 0.9.1 images and `verify` passes

### Requirement: Rollback guarded by backups
The deployment script's `upgrade` SHALL take a Postgres backup before every upgrade. CI SHALL compare two things between releases:
- LiteLLM Prisma migrations between the old and new digest;
- the Keycloak and Postgres major versions.

If a LiteLLM migration is destructive or a Keycloak or Postgres major changes, the release notes MUST mark rollback as "restore the pre-upgrade backup" instead of a version revert.

#### Scenario: Plain rollback
- **WHEN** 0.9.1 has no destructive LiteLLM migration and the operator sets `KEYCONNECT_VERSION` back to 0.9.0 and runs the deployment script's `upgrade`
- **THEN** every service runs the 0.9.0 images healthy

#### Scenario: Destructive LiteLLM migration
- **WHEN** CI finds a LiteLLM migration that drops a column between the two digests
- **THEN** the release notes say rollback requires restoring the pre-upgrade backup

#### Scenario: Keycloak major change
- **WHEN** release 0.10.0 moves Keycloak from major 25 to major 26
- **THEN** the release notes say a rollback to 0.9.x requires restoring the pre-upgrade backup

### Requirement: Signed images
Every published image SHALL be signed with cosign. The deployment script's `up` and `upgrade` MUST verify the signature of every KeyConnect image before starting anything. An operator MAY declare their own local builds with one local image prefix (`KEYCONNECT_LOCAL_IMAGES`); images under it are not checked, everything else is.

#### Scenario: Unsigned image refused
- **WHEN** the deployment script's `upgrade` pulls a `keyconnect-api` image whose cosign signature does not verify against the KeyConnect signing identity
- **THEN** the upgrade stops and the running version is unchanged

#### Scenario: First install verifies too
- **WHEN** the deployment script's `up` starts a setup whose `keyconnect-api` image has no valid signature
- **THEN** it stops before any module starts

#### Scenario: Local builds declared by a local prefix
- **WHEN** the setup sets `KEYCONNECT_LOCAL_IMAGES=keyconnect-local` and its KeyConnect images are `keyconnect-local/...` builds present on the machine
- **THEN** `up` starts them without a signature check, names each skipped image, warns that this is not for production, and still verifies every signed image outside that prefix

#### Scenario: Local prefix cannot name a registry
- **WHEN** `KEYCONNECT_LOCAL_IMAGES` contains a `.`, `:` or `/`, or is `localhost`
- **THEN** the deployment script refuses the setup before anything starts

#### Scenario: Missing local build
- **WHEN** a declared local image is not present on the machine
- **THEN** `up` stops before any module starts, saying that Docker would pull it from Docker Hub

#### Scenario: Offline image set
- **WHEN** the setup installs from a release's offline image set whose checksum matches the release's `SHA256SUMS`
- **THEN** no registry signature is checked (there is no registry), and the set's checksum is the check

### Requirement: Health checks and logs
Every long-running service SHALL have a health check and SHALL write its logs to stdout. This holds whether it is defined by an example or by the operator's own module. `/healthz` on keyconnect-api SHALL be public and reveal no data beyond status. Health checks SHALL run every 10 seconds with 3 retries, so a service that stops answering is unhealthy within 30 seconds.

#### Scenario: Unhealthy service
- **WHEN** a service stops answering its health check
- **THEN** the deployment script's `status` reports it as unhealthy within 30 seconds

### Requirement: Proxy access logs redact query strings
The edge's access and error logs SHALL omit query strings, so signed-URL signatures, OAuth codes and `state` values never reach a log, whatever proxy implements the edge.

#### Scenario: Signed download logged
- **WHEN** a user downloads an installer through `/downloads/0.9.0/app.dmg?sig=abc123&exp=1700000000`
- **THEN** no edge log line contains `sig=abc123`

### Requirement: Monthly restore drill
CI SHALL every month deploy a CI stack with the deployment script, make a dump with its backup module, restore it into a throwaway copy of the setup and run the startup smoke test against it.

#### Scenario: Drill
- **WHEN** the monthly restore drill runs
- **THEN** a throwaway copy starts from the CI-made dump and the smoke test passes, or the drill fails and alerts the maintainers

### Requirement: Operator restore check
The release bundle SHALL ship `restore-check.sh`, which restores the operator's latest backup into a throwaway copy of the operator's setup (the setup's own images and settings, its own project and volumes, no network egress, no edge and no backup service), runs the startup smoke test and reports pass or fail. A setup without the bundled Postgres and backup modules SHALL be refused with a message naming them.

#### Scenario: Operator checks a backup
- **WHEN** the operator runs `restore-check.sh` with the backup path, the encryption key and the setup file
- **THEN** the script reports pass when the throwaway copy starts healthy from the latest dump and removes the throwaway copy

#### Scenario: External Postgres
- **WHEN** the setup uses the operator's own Postgres (no postgres module)
- **THEN** the script exits non-zero, says the restore goes to the operator's Postgres with their tools, and starts nothing
