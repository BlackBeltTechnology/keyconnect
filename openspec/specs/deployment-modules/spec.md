# deployment-modules Specification

## Purpose
Lets an operator deploy the KeyConnect server on any infrastructure with one generic script, which runs operator-written modules and setups. KeyConnect ships no architecture.

## Requirements

### Requirement: Release ships no architecture
A server release SHALL contain the application images, the deployment script, the module format with its validator, the edge conformance suite and the example docs. It MUST NOT contain a compose file, proxy configuration, module or setup that the script uses without the operator choosing it.

#### Scenario: Bundle contents
- **WHEN** the 0.9.0 server release bundle is listed
- **THEN** it contains the deployment script, the module schema, the conformance suite and the example docs
- **AND** outside the example docs it contains no compose file, Caddyfile, Traefik configuration, module or setup file

#### Scenario: No implicit default
- **WHEN** the operator runs the deployment script without naming a setup file
- **THEN** it exits non-zero, deploys nothing, and names the setup-file argument and the examples index

### Requirement: Script codes no architecture
The deployment script MUST NOT reference any service name, hostname, port, proxy, database or orchestrator. Everything it deploys SHALL come from the operator's setup file and the modules that file names.

#### Scenario: New architecture without a script change
- **WHEN** an operator adds a module for a proxy KeyConnect has never documented and names it in their setup
- **THEN** the unchanged deployment script validates, plans and deploys it

### Requirement: Deployment commands
The deployment script SHALL provide the commands `check`, `plan`, `up`, `upgrade`, `down`, `status`, `backup`, `verify` and `migrate`. Each command SHALL take the setup file as input. `check` and `plan` MUST change nothing.

#### Scenario: Plan changes nothing
- **WHEN** the operator runs `plan` on a valid setup
- **THEN** it prints the modules, the resolved slot values (secrets masked) and what would start, and no container, network or volume is created or changed

#### Scenario: Unknown command
- **WHEN** the operator runs the script with command `deploy-all`
- **THEN** it exits non-zero and prints the list of commands

### Requirement: Module manifest
Each module SHALL be a directory with a manifest that declares:
- its runtime artifact;
- the settings it reads, with defaults, and the settings it requires;
- the slots it provides and requires;
- its preflight checks;
- its contract-test target where it provides an edge.

The script MUST reject a module whose manifest does not validate against the module schema.

#### Scenario: Invalid manifest
- **WHEN** a module manifest is missing its `provides` field
- **THEN** `check` fails before anything starts and names the module directory and the missing field

### Requirement: Slot resolution
The script SHALL wire modules only through slots. Before anything starts, it MUST fail if a required slot is unfilled or a slot is provided by two modules. The error MUST name the slot and the modules involved.

#### Scenario: Unfilled slot
- **WHEN** the setup names an edge module that requires `api.url` and no module provides it and no setting sets it
- **THEN** `check` fails and names slot `api.url` and the edge module

#### Scenario: Slot provided twice
- **WHEN** two modules in the setup both provide `db.keyconnect.url`
- **THEN** `check` fails and names both modules

### Requirement: Settings consistency checks
Before anything starts, the script SHALL reject settings that contradict each other or are unsafe. The error MUST name the setting to change.

#### Scenario: Trust everyone
- **WHEN** a trusted proxy range is set to `0.0.0.0/0` or `::/0`
- **THEN** `check` fails and names the trusted-proxies setting

#### Scenario: Trust everyone in another form
- **WHEN** the trusted proxies are given as a space-separated list containing `0.0.0.0/0`, as `0.0.0.0/1,128.0.0.0/1`, or as an entry that is neither an IP network nor a DNS name
- **THEN** `check` fails and names the trusted-proxies setting (each entry is read as the edges read it: commas or whitespace; no prefix shorter than /8, IPv6 /16)

#### Scenario: Engine-internal offline flag set by the operator
- **WHEN** `KEYCONNECT_OFFLINE` is set in the setup, its env file or the environment
- **THEN** the setup is refused: only the script sets it, after loading a checked offline image set (`KEYCONNECT_OFFLINE_IMAGES`)

#### Scenario: TLS off with an https listener
- **WHEN** the edge module's TLS setting is off and its listener scheme is `https`
- **THEN** `check` fails and names both settings

### Requirement: Preflight checks
Before `up` and `upgrade` change anything, the script SHALL run every module's preflight checks and stop at the first failure, naming the module, the check and the setting that controls it.

#### Scenario: Host port taken
- **WHEN** a module publishes host port 443 and another process already listens on 443
- **THEN** `up` stops before starting anything and names the module and its port setting

#### Scenario: External database unreachable
- **WHEN** a module's preflight check cannot reach the configured external Postgres URL
- **THEN** `up` stops before starting anything and names the module and the URL setting, without printing the password

### Requirement: Verify after every deployment
`up` and `upgrade` SHALL run `verify` against the setup's public URL once the modules are healthy. If the edge contract fails, the script MUST stop the edge modules, exit non-zero and report every failed rule. There SHALL be no option that skips this.

#### Scenario: Contract failure blocks the deployment
- **WHEN** an operator-written edge forwards `/key/generate` on the main host to LiteLLM and `up` runs
- **THEN** `verify` reports the failed rule, the edge modules are stopped and `up` exits non-zero

#### Scenario: Contract passes
- **WHEN** every edge rule holds after `up`
- **THEN** `up` exits 0 and prints the passed rule count

### Requirement: Upgrade keeps a backup first
`upgrade` SHALL verify the release images' signatures, run the setup's backup step and only then pull and restart. If either the signature check or the backup fails, it MUST change nothing. A setup without a backup module SHALL require the operator to confirm `upgrade` without a backup.

#### Scenario: Backup fails
- **WHEN** the backup step fails during `upgrade`
- **THEN** no image is pulled and every service keeps running its previous version

#### Scenario: Unsigned image
- **WHEN** an image named by the new version has no valid cosign signature
- **THEN** `upgrade` stops before the backup and changes nothing

### Requirement: Migrate an existing deployment
`migrate` SHALL write the operator's own modules and setup file from an existing `.env` into a directory the operator names. Deploying the result SHALL reproduce the previous single-host stack. It MUST NOT overwrite existing files.

#### Scenario: Migrated stack equals the old stack
- **WHEN** an operator with a 0.8 `.env` runs `migrate` and then `up` on the written setup
- **THEN** the same services, hosts and published ports run as before, and `verify` passes

#### Scenario: Target not empty
- **WHEN** the target directory already contains a setup file
- **THEN** `migrate` exits non-zero and writes nothing

#### Scenario: Same volumes and secrets
- **WHEN** the old stack ran under a compose project other than `keyconnect` (a `name:` in its compose files or `COMPOSE_PROJECT_NAME`)
- **THEN** the written setup uses that project, so the old volumes are reused, and every secret of the old `.env` reads back unchanged from the new `.env` (written owner-only)

#### Scenario: Custom content in the replicas file
- **WHEN** the old `compose.replicas.yaml` holds services that do not extend `litellm`, or other top-level keys
- **THEN** only the LiteLLM replicas become modules and `migrate` warns, naming the rest, which is not carried over

### Requirement: Old entry points redirect
For one release, `install.sh` and `upgrade.sh` SHALL exist only to print the matching deployment-script command and the migration steps, and exit non-zero.

#### Scenario: Old upgrade command
- **WHEN** an operator runs `./upgrade.sh` after upgrading the bundle
- **THEN** it prints the `migrate` and `upgrade` commands to run and exits non-zero without changing the stack
