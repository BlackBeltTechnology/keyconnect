# Deploying KeyConnect

KeyConnect deploys with `deploy.sh` from a **setup** you own: a `setup.toml` naming modules (the edge, LiteLLM,
keyconnect-api, Keycloak, Postgres, Redis, backups), their settings and a `.env` with the secrets. Every module can
be replaced by what you already run: your Traefik, Caddy or nginx in front, your Postgres, your Keycloak. Start from
an example in `docs/deploy/examples/` (its `README.md` helps you choose by proxy, TLS and managed services). You
deploy **by hand from a GitHub release**: every release carries the server next to the desktop installers. This
guide covers deploy, first admin, upgrade and migration from 0.x, rollback, backups and restore checks, operator
alerts and break-glass access. Paths below are relative to the extracted release bundle, `/opt/keyconnect`.

## 1. Deploy from a release

Every release `v<version>` (GitHub > Releases) has:

| File | What |
|---|---|
| `keyconnect-server-<version>.tar.gz` | `deploy.sh` and its engine (`deploy/`), every deployment example (`docs/deploy/examples/`, with the KeyConnect modules), `restore-check.sh`, `release.env` (this release), `images.lock` (every image pinned to its digest), this guide, LICENSE. |
| `keyconnect-server-images-<version>-<amd64\|arm64>.tar.gz` | Every image of the `single-host` example for one CPU (`docker save`), for servers without registry access. |
| `SHA256SUMS` | Hashes of every release file; `.asc` files are detached GPG signatures (key `keyconnect-gpg.asc`). |

Signed-in users also find the bundle and the image sets on the web app's Desktop app page, section "Server".

### Requirements

- A Linux server (amd64 or arm64) with Docker Engine 25+ and the Compose plugin 2.24+, 4 vCPU / 8 GB RAM,
  Python 3.11+ (`python3`; or `KEYCONNECT_PYTHON` pointing at one), `openssl`, `sha256sum`.
- A domain you control, `<domain>` below. Two DNS `A`/`AAAA` records pointing at the server (or your front
  proxy): `<domain>` and `gateway.<domain>`. There is no Keycloak admin host.
- `single-host`: inbound TCP 80 and 443 (and UDP 443 for HTTP/3), nothing else published; Caddy obtains the two
  TLS certificates automatically (ACME) on first start, so port 80 must be reachable. Other examples: their README.
- Online install: `docker login ghcr.io` with a token that can read the organisation's packages (the images are
  private); `cosign` is optional (`deploy.sh` falls back to the cosign container image).
- On your workstation: `age` (`age-keygen`) for the backup key pair.

### Install

```bash
V=<version>                                   # e.g. 0.9.0, no v
# download keyconnect-server-$V.tar.gz and SHA256SUMS (+ keyconnect-server-images-$V-<amd64|arm64>.tar.gz offline)
sha256sum --ignore-missing -c SHA256SUMS      # every downloaded file: OK
gpg --import keyconnect-gpg.asc && gpg --verify keyconnect-server-$V.tar.gz.asc   # when the release is GPG-signed
sudo mkdir -p /opt/keyconnect && sudo chown "$USER" /opt/keyconnect
tar -xzf keyconnect-server-$V.tar.gz -C /opt/keyconnect --strip-components=1
cd /opt/keyconnect
mkdir -p /etc/keyconnect && cp -R docs/deploy/examples/single-host docs/deploy/examples/_shared /etc/keyconnect/
cd /etc/keyconnect/single-host && cp .env.example .env && chmod 600 .env
```

Your setup lives outside the bundle (`/etc/keyconnect` here), so a newer bundle never overwrites it. Then:

| Where | What |
|---|---|
| `setup.toml` `KEYCONNECT_PUBLIC_URL` | `https://<domain>`. Nothing in the images is tied to a domain. |
| `setup.toml` `KEYCONNECT_VERSION` | `<version>` (the bundle's `release.env` names it). |
| `setup.toml` `KEYCONNECT_FIRST_ADMIN_EMAIL` | The first admin's email. You make that account with `jobs admin-password` (section 2). |
| `.env` every `CHANGE-ME` | `openssl rand -hex 32` each; `KEYCONNECT_ENCRYPTION_KEY=k1:$(openssl rand -base64 32)`. |
| `.env` `LITELLM_SALT_KEY` | `openssl rand -hex 32` on a new install. LiteLLM encrypts its stored deployments with it, so it can never change later (see "Upgrading to the release with the KeyConnect plugin" below for an existing install). |
| `.env` `BACKUP_AGE_RECIPIENT` | The public key printed by `age-keygen -o keyconnect-backup.key` **on your workstation**. Keep `keyconnect-backup.key` off the server. |
| `setup.toml` optional | `KEYCONNECT_ALERT_WEBHOOK_URL` (section 6), `KEYCONNECT_BACKUP_PATH` (dumps to a host directory), `KEYCONNECT_MIN_APP_VERSION` (desktop apps below it must update), `KEYCONNECT_CONFIG_DIR` (folder with `seed.yaml` and `config.yaml`, see section 11). |

`KEYCONNECT_ENCRYPTION_KEY` encrypts provider tokens, so losing `.env` loses every connected account: keep a copy
off the server. `deploy.sh plan setup.toml` shows every module, setting (secrets masked) and published port.

Start:

```bash
/opt/keyconnect/deploy.sh check setup.toml   # setup, modules, settings, preflight (ports free, Docker Compose)
/opt/keyconnect/deploy.sh up setup.toml      # start in order, wait healthy, then verify the edge route contract
/opt/keyconnect/deploy.sh status setup.toml  # every module healthy
```

Offline: set `KEYCONNECT_OFFLINE_IMAGES` in `setup.toml` to the image set (path relative to `setup.toml`) with
`SHA256SUMS` next to it; `check` and `up` verify it, `up` loads it and nothing is pulled.

The start order comes from the modules: Postgres and both Redis, then the one-shot `migrate` (KeyConnect schema),
`model-map-init` (LiteLLM cost map of the pinned digest) and `installers-init` (the release's installers and
server bundle into the `downloads` volume), Keycloak and `realm-sync`, keyconnect-api, LiteLLM (it needs the served
map), the edge, backups. `up` fails, naming the module, if one does not start or become healthy; if `verify` fails,
the edge is stopped again so nothing unsafe stays reachable. Compose commands for a running module:
`docker compose -p keyconnect <command>` (the setup's `KEYCONNECT_COMPOSE_PROJECT`).

Open `https://<domain>`; the sign-in page is Keycloak's at `https://<domain>/auth/realms/keyconnect`.

## 2. First admin (bootstrap)

KeyConnect owns the people, groups and roles. Keycloak only signs people in. So you do not create users or groups in
Keycloak. Set the first admin's email in `setup.toml` before `up`:

```toml
KEYCONNECT_FIRST_ADMIN_EMAIL = "alice@example.org"
```

Keycloak sends no confirmation or reset mail. After `up`, make the account on the server:

```bash
docker compose -p keyconnect exec keyconnect-api /venv/bin/python -m keyconnect_api.jobs admin-password
```

It prints the sign-in address, the email and a temporary password. Sign in, choose your own password, then add a
passkey if you like (see [Signing in](passkeys.md)). The first sign-in with that email gets the realm admin role, and
the grant is audited with source "configuration". The setting works only while no *active* realm admin exists: if
every admin is gone or suspended (for example after a database restore), the same email signing in again becomes an
active realm admin. `deploy.sh check` warns while it is empty. A lost password or second check: run the same command,
with `--lost-second-check` when the passkey or authenticator app is lost too
([details](get-started/first-admin.md#lost-password-or-second-check)).

From now on, realm admins manage people, groups and roles in the **KeyConnect** workspace of the LiteLLM admin site at
`https://gateway.<domain>`, behind KeyConnect's admin gate (second factor, at most 5 LiteLLM admin seats in grant
order). See [The KeyConnect plugin](admins/plugin.md).

There is no Keycloak admin console for admins. Keycloak's own console is a break-glass tool for operators on the
internal network only (section 8).

On the LiteLLM admin site the gate refuses writes to data KeyConnect owns (keys, teams, users, budgets, deployments,
access groups, UI and SSO settings) with "Managed by KeyConnect: change this in the KeyConnect workspace"; pausing an
account through `/model/update` still works. LiteLLM's Chat is off (`enable_chat_ui: false`); Moyai is left unused, and reconcile blocks any key it creates.
The policy is in keyconnect-api's gate, so it holds under any edge (bundled Caddy, your Traefik or nginx, a local
install) that calls `/internal/authz` and passes `X-Forwarded-Method` and `X-Forwarded-Uri`; `deploy.sh verify` checks
it (`admin-writes`). The KeyConnect workspace itself is served by keyconnect-api at `https://gateway.<domain>/kc-plugin/`
behind the same gate; LiteLLM's `ROOT_REDIRECT_URL=/kc-plugin/start` makes a browser's first visit open it, and
`DOCS_URL=/docs` keeps LiteLLM's API docs off `/`.

### Joining a group

A new person joins in one of two ways: a realm admin adds them in the plugin (**People → Add people**) with a temporary
password, or they use a group's invite (a group admin's personal link or an invite link). Someone who signs up without
either sees "You need an invite to join KeyConnect. Ask a group admin for an invite link." and has no
access.

Every person has exactly one home group. A person can also be **ask-only** in other groups: they and that group's
members can ask each other for tokens and give gifts, but never use each other's spare tokens. Realm admins set the
home group and ask-only groups in the plugin. Changing a home group ends gifts and asks and moves keys and the
person's own accounts, after a confirmation that lists those effects. Removing someone from an ask-only group ends
only the gifts and asks with that group's members.

### Subscriptions and provider terms

People can connect the plan they already pay for (Claude, ChatGPT, GitHub Copilot, Gemini, Kimi) and use it in every
tool, instead of paying again for API use. A provider may allow its plan only in its own apps: using it through
KeyConnect can break the provider's terms and get the account blocked. An API key has no such limit.

Group admins can connect accounts that belong to their group (web workspace, **My group > Accounts**): API keys
and subscription logins (Claude, ChatGPT, GitHub Copilot, Gemini, Kimi). Everyone in the group can then use them
through the group's spare tokens, up to 100%.

**Risk:** a subscription is a personal plan. One plan used by a whole group may break the provider's terms and get
the plan blocked. KeyConnect shows this warning before every group subscription login and starts the login only after
the admin confirms it. Allow it only when your company's agreement with the provider covers shared use. Subscription
logins are never shared with all groups; only API keys are.

### Prompt caching

Providers bill a cached prompt prefix at a fraction of the normal input price (Anthropic: a tenth). KeyConnect keeps
caching working on every provider, so a conversation through KeyConnect uses about the same quota as the same client
talking to the provider directly: it adds a cache breakpoint where the upstream needs one and the client set none,
gives the provider one id per conversation where it takes one, never changes the prompt prefix between turns, and records every provider's cached
input as the request's cache-read tokens (the cache share in the usage figures). Nothing to configure; to turn it all
off, set `KEYCONNECT_PROMPT_CACHE=off` in the LiteLLM environment (the older `KEYCONNECT_ANTHROPIC_PROMPT_CACHE=off`
still works).

| Account | How the provider caches | What KeyConnect does | Measured through KeyConnect |
|---|---|---|---|
| Claude, Anthropic API key | Breakpoints (`cache_control`) | Adds Anthropic's automatic breakpoint | 0.98x direct |
| OpenRouter, Anthropic models | Breakpoints | Adds OpenRouter's top-level breakpoint | Not yet |
| OpenRouter, other models | Automatic | Nothing | Not yet |
| GitHub Copilot, Claude models | Breakpoints (`copilot_cache_control`) | Marks the system prompt and the last message (chat completions) | Not yet |
| GitHub Copilot, other models | Automatic | Nothing | Not yet |
| ChatGPT | Automatic, routed by the session | Sends the conversation id as session id and cache key | Not yet |
| OpenAI API key, Kimi, DeepSeek | Automatic | Passes `prompt_cache_key` on | Not yet |
| Google AI Pro (Gemini) | Automatic, per session | Sends the conversation id as session id | Not yet |
| OpenCode Go | Automatic, routed by the session | Sends the conversation id (OpenCode refuses requests without one) | Not yet |
| Fireworks | Automatic, routed by the session | Sends the conversation id | Not yet |
| Z.ai GLM Coding Plan, Z.ai API | Automatic | Nothing | Not yet |
| Mistral | No prompt caching | Nothing | Not applicable |

The conversation id is a random-looking code made from the person's API key and the conversation; what the client uses
as its own id is not passed on. Leave `store_prompts_in_spend_logs` off in LiteLLM (the default here): with stored
prompts LiteLLM would look up earlier turns by this id.

A client that sets its own breakpoints (pi's Anthropic provider, Claude Code) is left as it is. "Measured" compares the
same 4-turn conversation sent directly and through KeyConnect (`tests/integration/live_cache.py`).

KeyConnect 0.4.0 and earlier did not add Anthropic's breakpoint: clients that talk to KeyConnect in the OpenAI style
(the pi package does) paid the whole conversation on every turn, about 10 times the Claude quota per turn, and could
drain a 5-hour window in minutes. Upgrade to a release with this fix.

## 3. Upgrade

Extract the newer release next to the old one and upgrade your setup with it (your setup, `.env`, the volumes and
the certificates stay):

```bash
V=<new version>
sha256sum --ignore-missing -c SHA256SUMS
mkdir -p /opt/keyconnect-$V && tar -xzf keyconnect-server-$V.tar.gz -C /opt/keyconnect-$V --strip-components=1
# setup.toml: KEYCONNECT_VERSION = "<new version>"
/opt/keyconnect-$V/deploy.sh upgrade /etc/keyconnect/single-host/setup.toml
```

`upgrade` first verifies the cosign signature of every KeyConnect image of that version (keyless, the release
workflow's identity; `KEYCONNECT_COSIGN_KEY=<public key>` for a registry mirror that re-signs), then runs every
module's `backup` hook (the backup module dumps the three databases: the rollback point), then does what `up` does,
`verify` included. If a signature does not verify or a backup fails (for example a full backup path) it stops
before anything changes. A setup without a backup module needs `--no-backup`, after your own backup. KeyConnect
has no admin updates page.

**Upgrading to the release with the KeyConnect plugin:** the LiteLLM module needs `LITELLM_SALT_KEY`, the key LiteLLM
encrypts its stored deployments with and signs the KeyConnect plugin's sign-in with. On an existing install LiteLLM
has used its master key for this so far: set `LITELLM_SALT_KEY` in `.env` to the value of `LITELLM_MASTER_KEY`, or
LiteLLM can no longer read the stored accounts. Do not use a new random value here: LiteLLM encrypted the credentials
it stores with the master key while no salt key was set, so any other value leaves them unreadable. Until you set it,
`deploy.sh plan` and `upgrade` stop before changing anything with "setting LITELLM_SALT_KEY is required … and not set"
and say the same. Only a new install sets a random value (`openssl rand -hex 32`), and never changes it later. Coming
from 0.x, `deploy.sh migrate` adds the line for you. `deploy.sh` gives
keyconnect-api only `KC_PLUGIN_AUTH_KEY`, derived as `urlsafe_base64(HMAC-SHA256(LITELLM_SALT_KEY, "keyconnect"))`;
keyconnect-api never receives the salt key itself. The edge then serves the plugin at
`https://gateway.<domain>/kc-plugin/` behind the admin gate, and answers `/kc-plugin/` with 404 on every other host
(`deploy.sh verify` checks it: `plugin-paths`). The conformance suite checks on every LiteLLM update that LiteLLM still
lists the plugin and that its sign-in decrypts with the derived key (`tests/conformance/test_plugin_registration.py`),
and that every new LiteLLM write route is classified for the admin gate (`test_litellm_write_routes.py`).

**Upgrading to the release that makes KeyConnect the owner of people and groups (from 0.4):** KeyConnect's
database already holds a copy of every group, membership, home group, admin and sharing rule (0.4 kept it current
from Keycloak). The upgrade turns that copy into KeyConnect's own records with one database migration (the `migrate`
step); it reads nothing from Keycloak. Before you upgrade:

1. Set `KEYCONNECT_FIRST_ADMIN_EMAIL` (recovery when no active admin is left).
2. Stop changing people, groups and roles in Keycloak and wait 5 minutes (one 0.4 sync), then upgrade.

What the upgrade does: group ids, members, home groups and sharing rules stay; admins keep their role and their
LiteLLM seat order; people disabled in Keycloak become **suspended**; a person in several groups without a home
group gets none (they see "You need an invite to join KeyConnect"; set their home group in the plugin). The
`migrate` output lists those people, groups with invalid sharing rules and the suspended people. `realm-sync` then
removes the `keyconnect-admin` and `keyconnect-group-admin` realm roles and the `kc-sync` client from Keycloak,
marks the email of every existing user as verified (you had already vetted them) and turns sign-up on. The Keycloak event listener, the 5-minute sync and the `kcadmin.<domain>` host are gone. From now
on change people and groups only in the KeyConnect workspace; disabling a user in Keycloak no longer blocks their
keys (suspend them in the plugin).

Rollback: restore the backup the upgrade took (section 7: all three databases, so Keycloak's roles with their
holders, `kc-sync` and the listener come back; recreate the `keyconnect` database empty first, `drop database
keyconnect with (force); create database keyconnect owner keyconnect; revoke all on database keyconnect from public`,
and restore its dump without `--clean`: this release added tables a clean restore cannot drop), then upgrade to 0.4
(section 4). Everything done after the upgrade
is lost: changes to people and groups, and Keycloak accounts, passwords and sign-ups made since. Do not re-run 0.4's
`realm-sync` instead of the restore: it would re-create the roles without their holders.

**Desktop sessions across upgrades.** The desktop app's session is a Keycloak offline session stored in Keycloak's
database. The realm sets its idle timeout to 90 days with no maximum lifetime, and the app refreshes it at least
twice a day while it runs, so people stay signed in until they sign out, a device is revoked, you suspend them, or
the app has not run for 90 days. `deploy.sh upgrade`, realm-sync and Keycloak restarts or image upgrades keep these
sessions (the L2 suite checks it). Changing the public URL ends them (the token issuer changes), and so does
deleting realm keys in the Keycloak console. A LiteLLM deployment of an account that disappears (deleted in the
LiteLLM admin site) is recreated and paused by an admin. When two or more accounts disappear at once and they are
more than 20% of the accounts (a LiteLLM restore), they are recreated unpaused and an alert is raised. KeyConnect
never disconnects an account by itself.

Keycloak imports the shipped realm only on first start. Realm settings added in later versions (flows,
policies, clients, roles, required actions; for example the password policy and brute force detection of the
security review 14.2 fixes, or the passkey policy and step-up flow) reach an existing realm by themselves: on
every `up` the one-shot `realm-sync` module (keycloak-config-cli, pinned by digest) applies the release's
`keyconnect-realm.json` after Keycloak is healthy, before keyconnect-api and the edge start. It never deletes users,
groups or anything that is not in the file, and an unchanged file changes nothing. If it fails, `up` stops there and
its output names the setting. A setting you changed by hand in the console that the file also sets is reset to the
file's value on the next `up`.

pi users: the pi provider is now the npm package `@blackbelt-technology/pi-keyconnect` (`pi install
npm:@blackbelt-technology/pi-keyconnect`; it registers the `keyconnect` provider and logs in through the server). If
you pasted the web client's manual `models.json` block, it is now named `keyconnect-manual`: rename the provider key
in your `models.json` (or remove the block once the package is installed) so it does not shadow the package's.

Desktop apps update themselves from `https://<domain>/updates/latest.json` (signed update files); raise
`KEYCONNECT_MIN_APP_VERSION` to force older apps to update.

### Coming from 0.x (`install.sh`, `upgrade.sh`)

Releases before this one deployed one fixed compose stack with `install.sh` and `upgrade.sh`; in the new bundle they
only print these steps. Once, with the old stack still running:

```bash
/opt/keyconnect-$V/deploy.sh migrate /opt/keyconnect/.env /etc/keyconnect   # writes /etc/keyconnect/single-host
/opt/keyconnect-$V/deploy.sh plan    /etc/keyconnect/single-host/setup.toml # review services, slots, ports
/opt/keyconnect-$V/deploy.sh upgrade /etc/keyconnect/single-host/setup.toml # verify, back up, replace, verify
```

`migrate` copies the `single-host` example, writes your domain (as `KEYCONNECT_PUBLIC_URL`, including
`KEYCONNECT_HTTPS_PORT`), backup path, config directory, trusted proxies and the new release's version into
`setup.toml`, keeps every secret in the new `.env` (adding `LITELLM_SALT_KEY` with the master key's value), turns each service of a `compose.replicas.yaml` into a LiteLLM
replica module, and keeps the compose project name, so the existing volumes (`keyconnect_pgdata`, ...) are used.
It refuses a target that already holds a setup. The old `.env` is not changed.

### Local builds

`up` and `upgrade` check the cosign signature of every KeyConnect image before anything starts. Images you build
yourself (a fork, a patch, the test and staging setups) have no KeyConnect signature, so they are refused. To run
them, build them under a **local name** and declare that name in `setup.toml`:

```toml
KEYCONNECT_REGISTRY = "keyconnect-local"        # docker build -t keyconnect-local/keyconnect-api:<tag> ...
KEYCONNECT_IMAGE_TAG = "<tag>"                   # optional; empty = KEYCONNECT_VERSION
KEYCONNECT_LOCAL_IMAGES = "keyconnect-local"    # images under keyconnect-local/ are not signature-checked
```

The rules keep this from weakening a production setup:

- The value must be one plain name: no `.`, `:` or `/`, and not `localhost`. Docker cannot read a name like that
  as a registry host, so `ghcr.io/...`, `registry.example.com/...` or `localhost:5000/...` are always checked.
- Only images under that name skip the check. Every other signed image (for example a released image you mix in)
  is still verified.
- Each local image must already be on the machine (`docker image inspect`). A missing one would be pulled from
  Docker Hub (`docker.io/keyconnect-local/...`), where anyone could publish it, so `up` stops before anything
  starts.
- `plan`, `check`, `up` and `upgrade` warn about it on every run, and every skipped image is named in the output.

If you run your own builds in production, the better practice is to push them to a registry you control, sign them
with your own key (`cosign sign --key ...`) and set `KEYCONNECT_COSIGN_KEY` to the public key: then they are
checked like a release. Keep `KEYCONNECT_LOCAL_IMAGES` for machines where you build and run the same images.

## 4. Rollback

A rollback is an upgrade to the previous release: set `KEYCONNECT_VERSION` back in `setup.toml` and run the
previous release's `deploy.sh upgrade setup.toml` (or the current one: the modules are the same unless the release
notes say otherwise). KeyConnect migrations are expand/contract: the previous **minor** version runs on the new
schema, except where a release sets a newer minimum rollback version. **0.5.2 sets it to 0.5.2:** you cannot go back to
0.5.1 or earlier without restoring the backup. Going back means restoring the backup the upgrade took. Read the release notes first:

- "Set `KEYCONNECT_VERSION` back ...": upgrade to the previous version as above.
- "**Rollback: restore the pre-upgrade backup**" (a destructive LiteLLM migration, a Postgres or Keycloak major
  change, or a previous release below the minimum rollback version): restore the dump the upgrade took (section 7), then upgrade to the previous version.

Rolling back from the first `deploy.sh` release to 0.x: extract the previous bundle and run its `upgrade.sh`; it
uses the same compose project and volumes.

A rollback by more than one minor version is refused: keyconnect-api exits with "rollback beyond one minor; restore
the backup".

## 5. Automated deploy (none)

No workflow deploys: deploy every release by hand (section 1), on each server with its own setup. Planned for the
Hetzner server cluster: the same per node with a health check (`/api/public/config`, LiteLLM `/ready`) and a
rollback (section 4) on any failure.

## 6. Backups, alerts and health

- The `backup` module writes encrypted (`age`) `pg_dump` sets of the `litellm`, `keyconnect` and `keycloak`
  databases nightly at `BACKUP_AT` (UTC, default 02:00) into `KEYCONNECT_BACKUP_PATH` (default: the Docker volume
  `<project>_backups`), named `<db>-<UTC time>.dump.age`. It keeps the 14 newest sets plus the first set of each of
  the 8 newest earlier ISO weeks. `deploy.sh backup setup.toml` takes one immediately. With your own Postgres
  (`external-postgres`), backups are yours.
- Back up **separately**, off the server: `.env` (all secrets, including `KEYCONNECT_ENCRYPTION_KEY`) and the
  age identity `keyconnect-backup.key`. Without them the dumps cannot be decrypted or used.
- Operator alerts go to `KEYCONNECT_ALERT_WEBHOOK_URL` as JSON (`incident`, `status` open/resolved, `title`,
  `detail`, times): backup failure, model catalog older than 6 h, LiteLLM reconcile drift, token refresh failures
  above 20% of accounts, admin-host sign-in failure bursts (10 or more failed admin sign-ins in 5 minutes, read from
  Keycloak's stored login errors). Without a URL they are only logged.
- Every service has a health check (`deploy.sh status setup.toml`, `docker compose -p keyconnect ps`); an
  unresponsive service turns unhealthy within 30 s. Logs go to stdout (`docker compose -p keyconnect logs`) without
  prompts, tokens or query strings. Join links carry their secret in the path: every shipped edge writes
  `/join/[redacted]` and `/api/web/invite-links/[redacted]`, and an edge of your own must mask the part after these
  prefixes too (`deploy.sh verify` checks it, rule `log-redaction`).
- Mail is optional. With SMTP set up, KeyConnect sends security notices. It never emails invites or password resets;
  group admins copy the join link and send it themselves.
- A LiteLLM replica is healthy (and gets traffic from Caddy) only once the KeyConnect plugin has loaded its first
  copy of the ledger from `redis-kc`: its readiness listener `http://<replica>:4001/ready` (Docker network only,
  never published or proxied) answers 503 until then. A replica started while `redis-kc` is down stays out of
  rotation until `redis-kc` is back.

### Adding a LiteLLM replica

One LiteLLM container runs one worker; scale by replicas. Each replica is a module (the `litellm-replicas`
example), and the edge lists each one as an inference upstream:

1. Copy `docs/deploy/examples/litellm-replicas/modules/litellm-2` next to your `setup.toml` as
   `modules/litellm-2` (rename it inside for a third: `litellm-3`), and add it to `modules` after the litellm line.
2. In `setup.toml` list every replica: `KEYCONNECT_LITELLM_UPSTREAMS = "http://litellm:4000 http://litellm-2:4000"`.
3. `deploy.sh up setup.toml`. The edge checks each upstream's readiness port every 2 s and only sends requests to
   ready replicas.

## 7. Restore and restore check

Moving to another server? See [Move to a new server](operate/move-server.md).

Check that your latest backup restores (monthly; maintainers run the same drill on a test stack monthly):

```bash
/opt/keyconnect/restore-check.sh /var/backups/keyconnect ~/keyconnect-backup.key /etc/keyconnect/single-host/setup.toml
```

It restores the newest complete set into a throwaway copy of your setup's data and application services (own
project `keyconnect-restorecheck`, own volumes, no network egress, no edge, no backup service), waits until every
service is healthy, checks keyconnect-api, prints `PASS` or `FAIL` (exit 1) and removes the throwaway copy. The
running deployment is not touched.

Restore for real (after a failed upgrade that needs it). A restore of the Keycloak database signs out every desktop
app that refreshed its session after the backup was taken (Keycloak rotates refresh tokens, so the restored database
does not know the app's newest token); those people sign in once again. An upgrade, a realm-sync run and a Keycloak
restart keep every desktop session.

```bash
P=keyconnect                                  # your KEYCONNECT_COMPOSE_PROJECT
/opt/keyconnect/deploy.sh export /etc/keyconnect/single-host/setup.toml ~/kc-compose   # holds your secrets
F=$(printf ' -f %s' ~/kc-compose/*.json)       # `run` needs these compose files
docker compose -p $P stop proxy litellm keyconnect-api keycloak backup
TS=<UTC time of the set, e.g. 20260301T020000Z>
B=/var/backups/keyconnect                      # KEYCONNECT_BACKUP_PATH, or the folder you copied the files to
for db in litellm keyconnect keycloak; do
  docker compose -p $P $F run --rm --no-deps -T -v "$B:/restore:ro" -v ~/keyconnect-backup.key:/identity:ro \
    --entrypoint sh backup -c "set -o pipefail; age -d -i /identity /restore/$db-$TS.dump.age \
      | pg_restore -U postgres -d $db --clean --if-exists --exit-on-error"
done
rm -rf ~/kc-compose
/opt/keyconnect/deploy.sh up /etc/keyconnect/single-host/setup.toml
```

## 8. Break-glass access to LiteLLM

The LiteLLM admin site and API are never published; only ports 80 and 443 are. If the admin gate or Keycloak is
unavailable, use the master key from inside the Docker network:

```bash
# Management API from inside the litellm container:
docker compose -p keyconnect exec litellm sh -c 'curl -s -H "Authorization: Bearer $LITELLM_MASTER_KEY" http://127.0.0.1:4000/model/info'

# LiteLLM UI through an SSH tunnel. The live LiteLLM never accepts the master key as a UI login
# (disable_env_credential_login), so start a temporary second LiteLLM on the same database from the image's
# break-glass config, published on the server's loopback only:
/opt/keyconnect/deploy.sh export /etc/keyconnect/single-host/setup.toml ~/kc-compose   # holds your secrets
F=$(printf ' -f %s' ~/kc-compose/*.json)       # `run` needs these compose files
docker compose -p keyconnect $F run --rm -d --no-deps --name litellm-breakglass -p 127.0.0.1:14000:4000 \
  litellm --port 4000 --num_workers 1 --config /app/keyconnect-breakglass.yaml
# on your workstation:
ssh -L 4000:127.0.0.1:14000 <server>     # then open http://localhost:4000/fallback/login, user admin + master key
                                          # (/ui goes straight to Keycloak SSO: AUTO_REDIRECT_UI_LOGIN_TO_SSO)
docker stop litellm-breakglass            # on the server, when done
rm -rf ~/kc-compose
```

The live proxy is never restarted for this, and LiteLLM's "Environment-credential login is enabled" warning does
not appear on it.

Changes made this way to KeyConnect-managed teams, keys or deployments are reverted by the reconcile job; use
break-glass for diagnosis and emergency blocking only.

### Keycloak's console (internal network only)

Keycloak's own admin console is not published on any host. Operators can reach it only from the internal Docker
network, for example through an SSH tunnel to the Keycloak container, with the bootstrap or a temporary master admin.
Use it only when Keycloak itself is broken. Do not use it to manage people, groups or roles: KeyConnect ignores what is
changed there.

Keycloak creates a temporary master-realm admin `bootstrap-admin` (password `KC_BOOTSTRAP_ADMIN_PASSWORD`) on its
first start. If it is gone (or you rotated it), create a new temporary one with `kc.sh bootstrap-admin` inside the
deployment's project (nothing is exposed):

```bash
/opt/keyconnect/deploy.sh export /etc/keyconnect/single-host/setup.toml ~/kc-compose   # holds your secrets
F=$(printf ' -f %s' ~/kc-compose/*.json)       # `run` needs these compose files
docker compose -p keyconnect $F run --rm -e PW='<new password>' keycloak bootstrap-admin user \
  --username temp-admin --password:env PW --optimized --no-prompt
docker compose -p keyconnect exec keycloak /opt/keycloak/bin/kcadm.sh config credentials \
  --server http://localhost:8080/auth --realm master --user temp-admin
rm -rf ~/kc-compose
```

## 9. Local staging

To try the production setup on your own machine (macOS or Linux with Docker), `ops/staging.sh` deploys the
`staging` example (`docs/deploy/examples/staging`) with `deploy.sh` as project `keyconnect-staging` (own volumes,
own images) under `kc.localhost`, which browsers and curl resolve to 127.0.0.1:

| Host | URL |
|---|---|
| Web app and sign-in | `https://kc.localhost:8443` |
| LiteLLM admin (gate) | `https://gateway.kc.localhost:8443` |

Differences from production: images are built from your checkout and tagged as release `0.0.0`; the installers
image is empty; TLS comes from Caddy's internal CA (`KEYCONNECT_TLS=internal`, never ACME); only `127.0.0.1:8443` is
published (host 443 is often taken, e.g. by Tailscale) and the public URL carries the port. The setup copy,
secrets (`.env`, generated on first start), the backup identity, backups and the config directory live in
`~/.keyconnect-staging` (`KC_STAGING_DIR`).

```bash
ops/staging.sh up            # build, deploy, verify (first start takes several minutes)
ops/staging.sh ca            # prints the path of the edge's root CA (~/.keyconnect-staging/setup/staging/root.crt)
# optional, drops the browser warning (macOS; Linux: copy to /usr/local/share/ca-certificates + update-ca-certificates)
sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain "$(ops/staging.sh ca)"
```

Make the first admin's account:

```bash
ops/staging.sh exec keyconnect-api /venv/bin/python -m keyconnect_api.jobs admin-password
```

Sign in at `https://kc.localhost:8443`, create a key under API access and point a tool at
`https://kc.localhost:8443/v1`. Tools that do not use the system trust store need the CA, e.g.
`NODE_EXTRA_CA_CERTS="$(ops/staging.sh ca)" pi` or `SSL_CERT_FILE=...` for Python.

The desktop app offers "KeyConnect on this computer" on its first Server step once the CA is trusted by the OS (it
checks only `https://kc.localhost:8443`; an untrusted or expired certificate shows nothing). It resolves
`kc.localhost` to 127.0.0.1 itself for that check; if the app cannot reach the server after "Use it" (a system
whose resolver does not map `*.localhost` to loopback, e.g. some Windows setups), add `127.0.0.1 kc.localhost` to
the hosts file. After staging was stopped for days, Caddy may serve an expired certificate until
`ops/staging.sh restart proxy`.

```bash
ops/staging.sh status                 # deploy.sh status; also plan, check, verify, backup
ops/staging.sh ps                     # any compose command: ps, logs -f keyconnect-api, ...
ops/staging.sh down                   # stop and free the port; volumes stay
ops/staging.sh down -v                # also delete the staging data (needed after realm changes)
```

## 10. How to release (maintainers)

`develop` is the work branch (default) and the only branch releases are tagged from; `master` only follows
published releases (the release workflow moves it, nobody pushes to it, no CI runs on it); there are no release
branches and no manual
version bumps. Pushing a version tag is the whole release:

```bash
git tag vX.Y.Z <commit on develop>   # a pre-release: vX.Y.Z-rc.N
git push origin vX.Y.Z
```

`release.yml` then, before anything builds (job `stamp`):

1. refuses a tag whose commit is not on `origin/develop`;
2. writes X.Y.Z into every version location (`.github/scripts/set-version.py`: Tauri config, Cargo.toml/.lock,
   npm manifests and lockfiles, pyprojects, uv.lock, `__version__`, openapi.json, the `single-host` example; Python
   locations take the PEP 440 form of a pre-release) and adds a `## X.Y.Z (date)` CHANGELOG section from the commit
   subjects since the previous tag. If you wrote `## Unreleased`, that section gets the version and date instead (a
   pre-release leaves it). The release text starts with this section;
3. commits that as `release X.Y.Z: version stamp [skip ci]` (github-actions[bot]; no commit if nothing changed)
   and moves the tag to the stamp commit;
4. builds, checks, signs and publishes exactly that commit (the rest of the release, sections above); a stable
   version becomes the repository's Latest release, a pre-release never does;
5. publishes `@blackbelt-technology/pi-keyconnect` (`client/pi-provider`, job `npm`, after the GitHub release) to
   npm with trusted publishing (OIDC, no token, no provenance attestation: the repository is private; dist-tag `next`
   for a pre-release, `latest` otherwise; a version already on npm is skipped; a dry run only runs
   `npm publish --dry-run`);
6. only after that (last job `branches`): fast-forwards `master` to the stamp commit (a merge
   when master has its own commits) and merges `master` back into `develop` (`--no-ff`, `[skip ci]`). A failed or
   cancelled run moves no branch.

npm bootstrap (once, before the first release tag; the package is in the `@blackbelt-technology` scope, so a scope
owner does it):

1. from `client/pi-provider`: set the version to `0.0.0-bootstrap` (not committed), `npm login`, then
   `npm publish --access public --tag next` (the first publish creates the package; a trusted publisher can only be
   attached to an existing package);
2. on npmjs.com, package settings > Trusted Publisher > GitHub Actions: organization `BlackBeltTechnology`,
   repository `keyconnect`, workflow `release.yml`, environment `release`;
   then package settings > Publishing access: "Require two-factor authentication and disallow tokens", so only the
   trusted publisher (a tag run in the tag-only `release` environment) can publish;
3. verify with a pre-release tag (`vX.Y.Z-rc.N`): the `npm` job publishes it with `next` and no token. No `NPM_TOKEN`
   secret exists anywhere.

Before a release, on a branch: set the newest LiteLLM `main-stable` digest (`ARG LITELLM_IMAGE` in
`ops/litellm/Dockerfile`) and the same version in `server/plugin/pyproject.toml` (a test fails when they differ), then
run the dry run and the live conformance suite on it. Write `## Unreleased` in `CHANGELOG.md` for the people who upgrade:
short, in plain words, `### Breaking changes` first (leave it out when there are none), then `### New` and `### Fixed`.

macOS signing is mandatory: a version tag fails before the macOS apps are built, and publishes nothing, when one of these
secrets of the `release` environment is missing (the error names it). Add it and re-run the failed jobs; no new tag.

| Secret | Value |
|---|---|
| `APPLE_CERTIFICATE` | the Developer ID Application certificate with its private key (`.p12`), base64 on one line |
| `APPLE_CERTIFICATE_PASSWORD` | password of the `.p12` |
| `APPLE_SIGNING_IDENTITY` | full name of the certificate, `Developer ID Application: … (TEAMID)` |
| `APPLE_ID` | Apple account used for notarization, a member of the team |
| `APPLE_PASSWORD` | app-specific password of that account (account.apple.com), not its login password |
| `APPLE_TEAM_ID` | team ID |

The certificate expires on 2028-01-10: replace the first three secrets before then. Published apps stay valid. A dry run
has no secrets, so only a tag tests signing: push a pre-release tag (`vX.Y.Z-rc.N`) first after changing one.

Re-running a failed run stamps nothing twice (the stamp commit is deterministic; an already-stamped tag is reused).
Pull `develop` after a release (CI merged into it).

Both branches are protected by repository rulesets (Settings > Rules > Rulesets), for admins too. Nobody can push to
`master`; `develop` takes only pull requests with green CI checks (no approval needed); neither can be deleted or
force-pushed. The one exception is the deploy key `release run (branches job)`, whose private half is the secret
`RELEASE_DEPLOY_KEY` of the `release` environment, so only a tag run can read it. If the job `branches` is refused,
the version is already published: replace the key (new deploy key with write access, new secret) and re-run the job.
Add no other deploy key with write access: the exception covers all of them.

Dry run (no tag, no commit, no push, no release; each job stamps only its own workspace, so it builds what the tag
would): `gh workflow run release.yml --ref develop -f dry_run=true -f version=X.Y.Z`.
The release (and its dry run) runs every stack test (L2 shards and overlays, recorded conformance, image checks,
previous-release api, L3), the deployment examples and the install test on every OS; push CI runs only the fast
tests. Run the dry run on a branch (`--ref <branch>`) before merging a change that needs the stack, such as a
LiteLLM bump; run the live conformance suite locally for a LiteLLM bump (`tests/conformance/AGENTS.md`).

## 11. Settings reference (addresses, edge, trust)

Every setting the images and the edge read. The full keyconnect-api list is `docs/architecture.md` §4.5. There is no compose-name default for service addresses: a deployment that leaves one unset fails at start and names it.

### Service addresses (required, no default)

| Setting | Read by | Example |
|---|---|---|
| `KEYCONNECT_DATABASE_URL` | keyconnect-api | `postgresql://keyconnect:…@db.corp.internal:5432/keyconnect` |
| `KEYCONNECT_REDIS_URL` | keyconnect-api, LiteLLM plugin (ledger) | `redis://redis-kc:6379/0` |
| `LITELLM_URL` | keyconnect-api | `http://litellm:4000` |
| `LITELLM_REPLICAS_HOST` | keyconnect-api | `litellm` (DNS name of every replica) |
| `KEYCLOAK_INTERNAL_URL` | keyconnect-api | `http://keycloak:8080/auth` |

### `seed.yaml` and `config.yaml`

Both live in the folder `KEYCONNECT_CONFIG_DIR` names (`config` in the examples). `seed.yaml` holds the settings of a
new server and is read until the server has its first group ([Install](get-started/install.md#4-write-your-settings-optional)).
`config.yaml` holds realm default sharing rules and model catalog settings that you keep in git; keyconnect-api reads
it as long as the server runs. To remove a setting, delete its line and keep the file. With several keyconnect-api
servers, give each the folder; one without the file leaves the values of the others alone.

A mistake in `seed.yaml` stops keyconnect-api before anything is set up. `deploy.sh up` then prints the file, the field
or line, and what is wrong; correct it and run `deploy.sh up` again.

### Mail and first admin

Mail is optional. Without `KEYCLOAK_SMTP_HOST` nothing is sent.

| Setting | Read by | Default |
|---|---|---|
| `KEYCLOAK_SMTP_HOST` | Keycloak (realm file, via `keycloak` and `realm-sync`) | empty: no mail (security notices only) |
| `KEYCLOAK_SMTP_FROM` | Keycloak | empty |
| `KEYCLOAK_SMTP_PORT` | Keycloak | `587` |
| `KEYCLOAK_SMTP_STARTTLS` / `KEYCLOAK_SMTP_SSL` | Keycloak | `true` / `false` |
| `KEYCLOAK_SMTP_AUTH`, `KEYCLOAK_SMTP_USER`, `KEYCLOAK_SMTP_PASSWORD` (`.env`) | Keycloak | `false`, empty, empty |
| `KEYCONNECT_FIRST_ADMIN_EMAIL` | keyconnect-api | empty (`check` warns): see section 2 |
| `KEYCONNECT_ADMIN_CHECK_DAYS` | keyconnect-api | `30` (1 to 90): realm admins confirm a second check (passkey or authenticator code) on the LiteLLM admin site at most once per this many days |

### Your Postgres

KeyConnect creates, provisions and backs up no database: run Postgres however your organisation does (managed
service, existing cluster, a container) and hand each component its connection as one standard `postgresql://`
URL. URLs are passed on whole, so libpq parameters work everywhere, e.g. TLS:
`?sslmode=verify-full&sslrootcert=/certs/ca.pem` (mount the CA where the component can read it).

| Database | Owner role | URL setting(s) | Used by |
|---|---|---|---|
| `keyconnect` | `keyconnect` | `KEYCONNECT_DATABASE_URL` | keyconnect-api and its `migrate` job (creates its tables) |
| `litellm` | `litellm` | `DATABASE_URL` and `LITELLM_DATABASE_URL` (same value) | LiteLLM (creates its tables, Prisma) |
| `keycloak` | `keycloak` | `KC_DB_URL` (JDBC form: `jdbc:postgresql://host:5432/keycloak?sslmode=…`), `KC_DB_USERNAME`, `KC_DB_PASSWORD` | Keycloak (creates its tables) |
| `litellm` (read only, optional) | `litellm_spend_ro` | `LITELLM_SPEND_DATABASE_URL` | keyconnect-api KPI cost cross-check; unset = cross-check skipped |

The three databases may live on one server or on three. Each owner role needs `CREATE` in its own database only.
Reference SQL (what the `single-host` example runs once as the Postgres superuser; adapt to your system):

```sql
CREATE ROLE keyconnect LOGIN PASSWORD '…';  CREATE DATABASE keyconnect OWNER keyconnect;
CREATE ROLE litellm    LOGIN PASSWORD '…';  CREATE DATABASE litellm    OWNER litellm;
CREATE ROLE keycloak   LOGIN PASSWORD '…';  CREATE DATABASE keycloak   OWNER keycloak;
REVOKE ALL ON DATABASE keyconnect, litellm, keycloak FROM PUBLIC;
-- optional, for the KPI cost cross-check: read access to LiteLLM's spend log only
CREATE ROLE litellm_spend_ro LOGIN PASSWORD '…';
GRANT CONNECT ON DATABASE litellm TO litellm_spend_ro;
-- in database litellm, after LiteLLM created its tables (or with an event trigger, see ops/postgres/init-databases.sh):
GRANT USAGE ON SCHEMA public TO litellm_spend_ro;
GRANT SELECT ON public."LiteLLM_SpendLogs" TO litellm_spend_ro;
```

Version: tested with Postgres 18 (the `single-host` example's image). Backups of your Postgres are yours; give
your setup a module with a `backup` hook that triggers them, or run `upgrade --no-backup` after your own backup.

To use databases that already hold a KeyConnect server's data, see
[Your own Postgres](operate/move-server.md#your-own-postgres): the new server needs the same `.env`.

### Public URL and hostnames

| Setting | Default | Meaning |
|---|---|---|
| `KEYCONNECT_PUBLIC_URL` | from `KEYCONNECT_DOMAIN` (+ deprecated `KEYCONNECT_HTTP_PORT`/`KEYCONNECT_HTTPS_PORT`) | Public scheme, host and port: issuer, cookies, links, admin origins. Independent of what the edge listens on. |
| `KEYCONNECT_LITELLM_ADMIN_HOST` | `gateway.<public host>` | LiteLLM admin site host |

### Client IP and trust

| Setting | Default | Meaning |
|---|---|---|
| `KEYCONNECT_EDGE_PEERS` | empty (trust nobody) | Hostnames or CIDRs of the KeyConnect edge. keyconnect-api reads `X-Forwarded-For` only from it or a trusted proxy. |
| `KEYCONNECT_TRUSTED_PROXIES` | empty | CIDRs of your front proxies (load balancer, Traefik, …). Read by the edge and keyconnect-api. The client IP is the right-most `X-Forwarded-For` address that is neither the edge nor a trusted proxy. Never `0.0.0.0/0`. |

### Edge limits and timing

| Setting | Default | Meaning |
|---|---|---|
| `KEYCONNECT_BODY_CAP_INFERENCE` | `32MB` | Body cap for `/v1/responses`, `/v1/chat/completions`, `/v1/messages`, `count_tokens` (413 above) |
| `KEYCONNECT_BODY_CAP_DEFAULT` | `1MB` | Body cap for every other route |
| `KEYCONNECT_READY_PORT` | `4001` | Plugin readiness listener; the edge health-checks `/ready` on it |
| `KEYCONNECT_EDGE_HEALTH_INTERVAL` | `2s` | Readiness check interval per LiteLLM replica |
| `KEYCONNECT_EDGE_HEALTH_TIMEOUT` | `2s` | Readiness check timeout |
| `KEYCONNECT_EDGE_AUTH_DIAL_TIMEOUT` | `5s` | Connect timeout of the admin-host auth check |
| `KEYCONNECT_EDGE_AUTH_TIMEOUT` | `10s` | Response timeout of the admin-host auth check (it fails closed) |

### Event streams through the edge

The desktop app gets live updates over `/api/app/events`, an event stream with a heartbeat every 30 seconds. Every
proxy between the app and keyconnect-api must pass it on as it is written: no response buffering, no compression,
and an idle timeout above 30 seconds. The shipped edges do this: Caddy flushes event streams at once, nginx has
`proxy_buffering off` and `proxy_read_timeout 600s`, HAProxy streams by default, and Traefik's body-cap middlewares
set `disableResponseBuffer: true` (Traefik 3.8 or later; without it the `buffering` middleware holds every response
until it ends).

`deploy.sh verify` checks this with rule `event-stream`: it opens the public `GET /api/public/stream-check` (comments
only, one every 2 seconds for 20 seconds, 6 per minute per address, no token needed) and passes when the first
comment arrives within 5 seconds and none is more than 5 seconds late.

### The app says Reconnecting

The desktop footer reads "Connected" while the app reached the server in the last minute, by the event stream or by
its 60-second poll, and "Reconnecting…" only after a minute without either. So "Reconnecting…" means the app cannot
reach the server at all: check that `https://<domain>/healthz` answers from the user's network.

If live updates lag (asks and gifts show up only after up to a minute) while the footer says "Connected", a proxy
buffers or cuts the event stream:

1. Run `deploy.sh verify <setup.toml>` from outside, through every proxy and load balancer in front of the edge.
   `event-stream` fails with "The event stream is buffered by a proxy: turn response buffering off for
   /api/app/events" when one holds the stream back.
2. Turn response buffering and compression off for `/api/app/events` on that proxy (nginx `proxy_buffering off`,
   Traefik `disableResponseBuffer: true` on a `buffering` middleware, a cloud load balancer's streaming or HTTP/1.1
   setting), and set its idle timeout above 30 seconds.
3. The app writes each stream drop to its standard error (`keyconnect: event stream to <server> ended after N s:
   <reason>`), which shows when the stream ends and why.

## 12. Deployment script, setups and modules

`ops/deploy.sh` (in a release bundle: `./deploy.sh`) deploys whatever your **setup** describes. It knows no
service, host, port, proxy or orchestrator. Everything comes from your setup file and the **modules** it names.
KeyConnect ships no setup and no module: copy one from `docs/deploy/examples/` and keep it next to your `.env`.
The engine needs `python3` 3.11 or newer and nothing else (set `KEYCONNECT_PYTHON` for another interpreter).

```text
deploy.sh <command> <setup.toml>
  check    validate setup and modules, run every preflight hook; changes nothing
  plan     modules in start order, resolved slots (secrets masked), published ports; runs no hook
  up       preflight, start modules in order, wait until healthy, verify the edge contract
  upgrade  verify image signatures, back up, then as up
  down     stop modules in reverse order
  status   health of every module
  backup   run every backup hook
  verify   run the edge route contract against KEYCONNECT_PUBLIC_URL
  migrate  migrate <.env> <dir>: write your own setup from an existing .env
```

Exit codes: 0 ok, 1 failed (the message names the file, module, slot or setting to fix), 2 usage.

### Setup file

```toml
# setup.toml
[setup]
name = "hello"
modules = ["modules/hello"]      # module directories, relative to this file; order breaks start-order ties
# env_file = ".env"              # default: .env next to this file (secrets live there, never in TOML)

[settings]                       # non-secret values
KEYCONNECT_PUBLIC_URL = "https://kc.example.com"

[slots]                          # fill a slot directly: an external service needs no module, just a value
"redis.ledger.url" = "redis://cache.corp.internal:6379/0"
```

Settings layer, later wins: module defaults < `[settings]` < the env file < the process environment.
Two modules with different defaults for one setting are an error: set it in `[settings]`.

### Module

A module is a directory you own: `module.toml` plus executable hooks. Its schema is `deploy/module.schema.json`.

```toml
# modules/hello/module.toml
[module]
name = "hello"
description = "Smallest possible module"
requires = []                    # slots this module needs (also implied by ${slot:...} in templates)
publishes = []                   # host addresses it binds, e.g. "0.0.0.0:443" (shown by plan)

[settings.PG_PASSWORD_KEYCONNECT]
required = true
secret = true                    # masked by plan and in hook error output
doc = "Password of the keyconnect database user (in .env)"

[settings.HELLO_GREETING]
default = "hello"
doc = "What the up hook prints"
warn_empty = "the greeting is empty"  # optional: check/plan warn while the setting is empty (never fails)
# missing_hint = "..."           # optional, with required: added to the "required ... and not set" error (what to set)

[provides]                       # slots this module fills; values are templates
"db.keyconnect.url" = "postgresql://keyconnect:${PG_PASSWORD_KEYCONNECT}@db.corp.internal:5432/keyconnect"

[env]                            # extra environment for the hooks
GREETING = "${HELLO_GREETING} from ${slot:db.keyconnect.url}"

[hooks]
up = "hooks/up"
```

```sh
# modules/hello/hooks/up
#!/bin/sh
echo "$GREETING"
```

With `PG_PASSWORD_KEYCONNECT=…` in `.env`, these three files are a complete setup: `deploy.sh check setup.toml`
passes (a test runs exactly these blocks).

- **Templates:** `${NAME}` is a setting, `${slot:a.b}` a slot, `$$` a literal `$`. An unknown name is an error.
  `${late:a.b}` reads a slot without starting after its provider: for an address a service calls only once it
  runs (keyconnect-api calls LiteLLM, which needs keyconnect-api at start). Without it such pairs are a cycle.
- **Slots** are named strings (`api.url`, `db.keyconnect.url`, `route-contract`, …). Exactly one module or the
  setup's `[slots]` fills each. A module starts after every module whose slots it uses; `down` runs in reverse.
  An unfilled slot, a slot filled twice or a cycle fails `check`, naming slot and modules.
- **Settings checks:** `KEYCONNECT_TRUSTED_PROXIES` / `KEYCONNECT_EDGE_PEERS` never contain `0.0.0.0/0` or `::/0`;
  `KEYCONNECT_TLS=off` (a front proxy terminates TLS) contradicts `KEYCONNECT_EDGE_SCHEME=https`. Deprecated:
  `KEYCONNECT_SCHEME` and `KEYCONNECT_HTTPS_PORT` become `KEYCONNECT_PUBLIC_URL`, `KEYCONNECT_TLS_LOCAL_CERTS`
  becomes `KEYCONNECT_TLS=internal` (one release, with a warning; old and new together is an error).

### Hooks

Each hook is an executable in the module, run without a shell, in the module directory. Its environment is
yours, plus every resolved setting, plus the module's `[env]`, plus `KC_DEPLOY_SETUP_DIR`, `KC_DEPLOY_SETUP`,
`KC_DEPLOY_MODULE`, `KC_DEPLOY_MODULE_DIR`, `KC_DEPLOY_HOOK`. Secrets are only ever in the environment, never on
the command line.

| Hook | Called by | Contract |
|---|---|---|
| `preflight` | `check`, `up`, `upgrade` | Read-only checks (port free, URL reachable, version). Exit non-zero with a message naming the setting to fix. |
| `up` | `up`, `upgrade` | Start or update what the module runs. Exit 0 when started. |
| `down` | `down`; on a failed `verify` for edge modules | Stop it. |
| `status` | `status`, health wait | Print JSON `{"healthy": true\|false, "detail": "..."}`. |
| `logs` | `verify` (edge log checks) | Print log lines since the RFC 3339 time given as the first argument. |
| `backup` | `backup`, `upgrade` | Take a backup; non-zero stops the upgrade before anything changes. |

### Lifecycle and failures

| Command | Order | Stops with exit 1 when | What changed then |
|---|---|---|---|
| `check` | every module | a module or setup is invalid, a slot or setting fails, a `preflight` hook fails | nothing |
| `plan` | start order | the setup is invalid | nothing |
| `up` | 1. for each module: published ports free (unless the module's `status` says it already runs), then its `preflight` · 2. `up` hooks in start order · 3. every `status` healthy within `KEYCONNECT_DEPLOY_HEALTH_TIMEOUT` (600 s) · 4. `verify` | a preflight, an `up` hook (named), the health wait (each unhealthy module, its detail and its last error lines) or `verify` fails | before step 2: nothing. `verify` failing stops every module that provides `route-contract`. |
| `upgrade` | 1. cosign-verify every `signed_images` entry (`KEYCONNECT_COSIGN_IDENTITY`, `KEYCONNECT_COSIGN` or `cosign` on `PATH`, else the cosign container) · 2. every `backup` hook · 3. as `up` | a signature or a backup fails; no module has a `backup` hook and `--no-backup` was not given | before step 3: nothing |
| `down` | reverse start order | a `down` hook fails | the modules before it are stopped |
| `status` | start order | any module is unhealthy | nothing |
| `backup` | start order | a `backup` hook fails, or no module has one | the backups taken so far |

`signed_images` lists only KeyConnect release images (cosign identity of the KeyConnect release workflow);
third-party images such as Postgres are pinned by digest in your modules instead.
