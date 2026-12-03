# Deploying KeyConnect

KeyConnect runs as one Docker Compose stack on one server (design D16). You deploy it **by hand from a GitHub
release**: every release carries the server next to the desktop installers. This guide covers deploy, first admin,
upgrade, rollback, backups and restore checks, operator alerts and break-glass access. Paths below are relative to
the install directory, `/opt/keyconnect` (the extracted bundle; `ops/` in a source checkout).

## 1. Deploy from a release

Every release `v<version>` (GitHub > Releases) has:

| File | What |
|---|---|
| `keyconnect-server-<version>.tar.gz` | The stack: `compose.yaml` + `compose.prod.yaml`, `compose.release.yaml` (every image pinned to this release's digest), Caddyfile, Keycloak realm and theme, LiteLLM config, Postgres init, backup and restore-check tooling, `.env.example`, `install.sh`, this guide, LICENSE. |
| `keyconnect-server-images-<version>-<amd64\|arm64>.tar.gz` | Every image of the stack for one CPU (`docker save`), for servers without registry access. |
| `SHA256SUMS` | Hashes of every release file; `.asc` files are detached GPG signatures (key `keyconnect-gpg.asc`). |

Signed-in users also find the bundle and the image sets on the web app's Desktop app page, section "Server".

### Requirements

- A Linux server (amd64 or arm64) with Docker Engine 25+ and the Compose plugin 2.24+, 4 vCPU / 8 GB RAM,
  `openssl`, `sha256sum`.
- A domain you control, `<domain>` below. Three DNS `A`/`AAAA` records pointing at the server:
  `<domain>`, `gateway.<domain>`, `kcadmin.<domain>`.
- Inbound TCP 80 and 443 (and UDP 443 for HTTP/3). Nothing else is published. Caddy obtains the three TLS
  certificates automatically (ACME) on first start; port 80 must be reachable for that.
- Online install: `docker login ghcr.io` with a token that can read the organisation's packages (the images are
  private); `cosign` is optional (`install.sh` falls back to the cosign container image).
- On your workstation: `age` (`age-keygen`) for the backup key pair.

### Install

```bash
V=<version>                                   # e.g. 0.9.0, no v
# download keyconnect-server-$V.tar.gz and SHA256SUMS (+ keyconnect-server-images-$V-<amd64|arm64>.tar.gz offline)
sha256sum --ignore-missing -c SHA256SUMS      # every downloaded file: OK
gpg --import keyconnect-gpg.asc && gpg --verify keyconnect-server-$V.tar.gz.asc   # when the release is GPG-signed
sudo mkdir -p /opt/keyconnect && sudo chown "$USER" /opt/keyconnect
tar -xzf keyconnect-server-$V.tar.gz -C /opt/keyconnect --strip-components=1
cp SHA256SUMS keyconnect-server-images-$V-*.tar.gz /opt/keyconnect/ 2>/dev/null   # offline only
cd /opt/keyconnect
./install.sh init <domain>                    # .env from .env.example with generated secrets (mode 600)
```

Then fill in the rest of `.env`:

| Line | Value |
|---|---|
| `KEYCONNECT_DOMAIN` | `<domain>` (set by `init <domain>`). Nothing in the images is tied to a domain. |
| `BACKUP_AGE_RECIPIENT` | The public key printed by `age-keygen -o keyconnect-backup.key` **on your workstation**. Keep `keyconnect-backup.key` off the server. |
| `KEYCONNECT_ALERT_WEBHOOK_URL` | Optional: operator alert webhook (see section 6). |
| `BACKUP_PATH` | Optional: host directory for dumps, default `/var/backups/keyconnect`. |
| `KEYCONNECT_MIN_APP_VERSION` | Optional: desktop apps below it must update (HTTP 426). |

`init` generated every other secret (`openssl rand`); `KEYCONNECT_ENCRYPTION_KEY` encrypts provider tokens, so
losing `.env` loses every connected account: keep a copy off the server. `install.sh` manages `KEYCONNECT_VERSION`,
`KEYCONNECT_REGISTRY`, `KEYCONNECT_COSIGN_IDENTITY` and `COMPOSE_FILE` from the bundle's `release.env`; don't edit
them.

Start:

```bash
./install.sh up          # online: verify the cosign signature of every KeyConnect image, pull (by digest), start
                         # offline: check the image set against SHA256SUMS, docker load, start (nothing pulled)
./install.sh status      # 8 services healthy; migrate, model-map-init, installers-init exited 0
```

`up` refuses an `.env` that still has a `CHANGE_ME` value. Start order is enforced by Compose: Postgres, then
`migrate` (KeyConnect schema) and `model-map-init` (LiteLLM cost map of the pinned digest), then keyconnect-api,
then LiteLLM (it needs the served map) and Keycloak, then the proxy. `installers-init` copies the release's
installers and the server bundle into the `downloads` volume. Every `docker compose` command run in
`/opt/keyconnect` uses the production stack (`COMPOSE_FILE` in `.env`).

Open `https://<domain>`; the sign-in page is Keycloak's at `https://<domain>/auth/realms/keyconnect`.

## 2. First admin (bootstrap)

Keycloak creates a temporary master-realm admin `bootstrap-admin` (password `KC_BOOTSTRAP_ADMIN_PASSWORD`) on its
first start. If it is gone (or you rotated it), create a new temporary one with `kc.sh bootstrap-admin`:

```bash
docker compose run --rm -e PW='<new password>' keycloak bootstrap-admin user \
  --username temp-admin --password:env PW --optimized --no-prompt
```

Create your own KeyConnect admin in the `keyconnect` realm with that account (inside the container; nothing is
exposed):

```bash
kc() { docker compose exec -T keycloak /opt/keycloak/bin/kcadm.sh "$@"; }
kc config credentials --server http://localhost:8080/auth --realm master \
  --user bootstrap-admin --password "$(sed -n 's/^KC_BOOTSTRAP_ADMIN_PASSWORD=//p' .env)"
kc create users -r keyconnect -s username=alice -s email=alice@example.org -s enabled=true \
  -s firstName=Alice -s lastName=Admin \
  -s 'requiredActions=["CONFIGURE_TOTP","UPDATE_PASSWORD"]'
kc set-password -r keyconnect --username alice --new-password '<one-time password>' --temporary
kc add-roles -r keyconnect --uusername alice --rolename keyconnect-admin
kc create groups -r keyconnect -s name=team                     # every user needs exactly one group
GID=$(kc get groups -r keyconnect -q search=team --fields id --format csv --noquotes)
UID_=$(kc get users -r keyconnect -q username=alice --fields id --format csv --noquotes)
kc update users/$UID_/groups/$GID -r keyconnect -n
```

Alice signs in at `https://<domain>`, sets her password and an authenticator app (the admin hosts require a
second factor: a passkey or an authenticator app code; users add a passkey as in `docs/passkeys.md`). From now on admins manage users and groups in the Keycloak console at
`https://kcadmin.<domain>/auth/admin/keyconnect/console/` and the LiteLLM admin site at `https://gateway.<domain>`,
both behind KeyConnect's admin gate (`keyconnect-admin` role, second factor, at most 5 LiteLLM admin seats in grant
order). Then remove the temporary master admin: `kc delete users/<id> -r master`.

### A person in more than one team (ask-only teams)

Every user needs one home team. A user in two or more groups is suspended (keys blocked, own accounts paused) unless
the user attribute `keyconnect.homeGroup` names one of them by path, for example `/platform`. Then that group is the
home team (keys, own accounts, the group's spare tokens, limits, usage) and the user's other groups are **ask-only**:
the user and their members can ask each other for tokens and give gifts, but never use each other's spare tokens. Set
it in the Keycloak console (Users, the user, Details: `keyconnect.homeGroup`; the realm declares it, admins only) or:

```bash
kc update users/$UID_ -r keyconnect -s 'attributes."keyconnect.homeGroup"=["/platform"]'
```

Changing the home team counts as a group change (gifts and asks end); removing someone from an ask-only group ends
only the gifts and asks with that group's members.

### Claude Code compat (config file)

On a Claude Pro/Max subscription Anthropic serves some models (e.g. `claude-haiku-5-5`) only to Claude Code: any
other client gets 429 `rate_limit_error` "Error". So KeyConnect, **by default**, makes requests on Claude
subscription (OAuth) accounts look like Claude Code: it puts Claude Code's identity line before the client's system
prompt (as its own first block; the client's prompt is unchanged) and sends Claude Code's user agent, `x-app: cli`
and the `claude-code-20250219` beta. Anthropic API-key and Z.ai accounts, and Claude Code itself, are left alone.

**Risk:** presenting other clients as Claude Code may breach Anthropic's consumer terms and can get the
subscription account banned. Leaving compat on means the operator accepts that risk; turn it off to stop it (those
models then answer 429 again on subscriptions).

Settings live in the git-managed config file (`$KEYCONNECT_CONFIG_DIR/config.yaml`, mounted at
`/etc/keyconnect/config.yaml`); every key is optional:

```yaml
compat:
  claudeCode:
    enabled: true          # false turns compat off
    identity: "You are Claude Code, Anthropic's official CLI for Claude."
    version: "2.1.327"     # Claude Code version in the user agent; bump it by hand, nothing updates it
    headers:               # optional extra headers; anthropic-beta values are added to the others
      anthropic-beta: "some-beta-2025-01-01"
```

keyconnect-api checks the file at start and every 30 s and the gateway picks a change up within seconds: no
restart, no reconnecting accounts. An invalid section (a line break in a value, an `authorization`/`x-api-key`
header, a beta value that is not a plain beta name, an unknown key) is refused with an error in the keyconnect-api
log (`compat.claudeCode in ... refused`) and the last valid settings stay in force.

A model that Anthropic still refuses on one subscription cools down only for that account and model (30 s, doubling
up to 5 min); the account keeps serving other models, and when no account can serve it the client gets Anthropic's
own status and message.

## 3. Upgrade

The same steps with the newer release, in the same directory (`.env`, the volumes and the certificates stay):

```bash
V=<new version>
sha256sum --ignore-missing -c SHA256SUMS
tar -xzf keyconnect-server-$V.tar.gz -C /opt/keyconnect --strip-components=1
cd /opt/keyconnect && ./install.sh upgrade
```

`upgrade` takes a Postgres backup with the running `backup` service first, then verifies, pulls (or loads the
offline set) and restarts (`up -d --wait`; `migrate` finishes before keyconnect-api starts). If a signature does
not verify or the backup fails (for example a full backup path) it stops before pulling and the running version
stays as it is. Online, it runs the bundle's `upgrade.sh` (verify, backup, pull, restart). KeyConnect has no admin
updates page.

Keycloak imports the shipped realm only on first start. Realm settings added in later versions (flows,
policies, clients, roles, required actions; for example the password policy and brute force detection of the
security review 14.2 fixes, or the passkey policy and step-up flow) reach an existing realm by themselves: on
every `up` the one-shot `realm-sync` service (keycloak-config-cli, pinned by digest) applies
`ops/keycloak/realm/keyconnect-realm.json` after Keycloak is healthy, and the proxy starts only after it
succeeded. It never deletes users, groups or anything that is not in the file, and an unchanged file changes
nothing. If it fails, `docker compose logs realm-sync` names the setting. A setting you changed by hand in the
console that the file also sets is reset to the file's value on the next `up`.

Desktop apps update themselves from `https://<domain>/updates/latest.json` (signed update files); raise
`KEYCONNECT_MIN_APP_VERSION` to force older apps to update.

## 4. Rollback

A rollback is an upgrade to the previous release: extract the previous release's `keyconnect-server-<v>.tar.gz`
over `/opt/keyconnect` and run `./install.sh upgrade`. KeyConnect migrations are expand/contract: the previous
**minor** version runs on the new schema. Read the release notes first:

- "Set `KEYCONNECT_VERSION` back ...": install the previous bundle as above.
- "**Rollback: restore the pre-upgrade backup**" (a destructive LiteLLM migration, or a Postgres or Keycloak major
  change): restore the dump the upgrade took (section 7), then install the previous bundle.

A rollback by more than one minor version is refused: keyconnect-api exits with "rollback beyond one minor; restore
the backup".

## 5. Automated deploy (not used yet)

Deployment is manual (section 1). `.github/workflows/deploy.yml` never runs on its own: run by hand (Actions >
deploy > Run workflow) it only verifies the cosign signatures of a release's images in the GitHub environment
`production`. Planned: on the Hetzner server cluster, node by node over SSH, install the release bundle and run
`./install.sh upgrade`, health-check (`/api/public/config`, LiteLLM `/ready`) and roll the node back (section 4) on
any failure. Secrets it would need in `production`: `HETZNER_SSH_KEY`, `HETZNER_SSH_KNOWN_HOSTS`, `HETZNER_HOSTS`,
`HETZNER_SSH_USER`, `HETZNER_OPS_DIR`, `GHCR_PULL_TOKEN` (the images are private packages of the GitHub
organisation, registry `ghcr.io/blackbelttechnology`).

## 6. Backups, alerts and health

- The `backup` service writes encrypted (`age`) `pg_dump` sets of the `litellm`, `keyconnect` and `keycloak`
  databases nightly at `BACKUP_AT` (UTC, default 02:00) into `BACKUP_PATH`, named `<db>-<UTC time>.dump.age`. It
  keeps the 14 newest sets plus the first set of each of the 8 newest earlier ISO weeks. `docker compose exec
  backup /usr/local/bin/backup.sh now` takes one immediately.
- Back up **separately**, off the server: `.env` (all secrets, including `KEYCONNECT_ENCRYPTION_KEY`) and the
  age identity `keyconnect-backup.key`. Without them the dumps cannot be decrypted or used.
- Operator alerts go to `KEYCONNECT_ALERT_WEBHOOK_URL` as JSON (`incident`, `status` open/resolved, `title`,
  `detail`, times): backup failure, model catalog older than 6 h, LiteLLM reconcile drift, token refresh failures
  above 20% of accounts, admin-host sign-in failure bursts. Without a URL they are only logged.
- Every service has a health check (`docker compose ps`); an unresponsive service turns unhealthy within 30 s.
  Logs go to stdout (`docker compose logs`) without prompts, tokens or query strings.
- A LiteLLM replica is healthy (and gets traffic from Caddy) only once the KeyConnect plugin has loaded its first
  copy of the ledger from `redis-kc`: its readiness listener `http://<replica>:4001/ready` (compose network only,
  never published or proxied) answers 503 until then. A replica started while `redis-kc` is down stays out of
  rotation until `redis-kc` is back.

### Adding a LiteLLM replica

One LiteLLM container runs one worker; scale by replicas. Each replica is its own compose service, and Caddy lists
each one as an inference upstream:

1. Add a file `compose.replicas.yaml` next to `compose.yaml`, `install.sh` adds it to `COMPOSE_FILE`
   on `up`/`upgrade`, and define each extra replica under a new
   service name with the release image:

   ```yaml
   services:
     litellm-2:
       extends: { file: compose.yaml, service: litellm }
       build: !reset null
       image: ${KEYCONNECT_REGISTRY:-ghcr.io/keyconnect}/keyconnect-litellm:${KEYCONNECT_VERSION:?}
   ```

2. In `.env` list every replica (space-separated, `<service>:4000`):
   `KEYCONNECT_LITELLM_UPSTREAMS=litellm:4000 litellm-2:4000`. The default is the single `litellm:4000`.
3. `./install.sh up` (Caddy is recreated with the new list). Caddy checks each upstream's readiness port
   every 2 s and only sends requests to ready replicas.

## 7. Restore and restore check

Check that your latest backup restores (monthly is a good habit; CI runs the same drill monthly):

```bash
./restore-check.sh /var/backups/keyconnect ~/keyconnect-backup.key
```

It restores the newest complete set into a throwaway stack (own project `keyconnect-restorecheck`, own volumes,
no network egress, no proxy, no backup service), waits until every service is healthy, checks keyconnect-api,
prints `PASS` or `FAIL` (exit 1) and removes the throwaway stack. The running stack is not touched.

Restore for real (after a failed upgrade that needs it):

```bash
cd /opt/keyconnect
docker compose stop proxy litellm keyconnect-api keycloak backup
TS=<UTC time of the set, e.g. 20260301T020000Z>
for db in litellm keyconnect keycloak; do
  docker compose run --rm --no-deps -T -v "$BACKUP_PATH:/restore:ro" -v ~/keyconnect-backup.key:/identity:ro \
    --entrypoint sh backup -c "set -o pipefail; age -d -i /identity /restore/$db-$TS.dump.age \
      | pg_restore -h postgres -U postgres -d $db --clean --if-exists --exit-on-error"
done
docker compose up -d --wait
```

## 8. Break-glass access to LiteLLM

The LiteLLM admin site and API are never published; only ports 80 and 443 are. If the admin gate or Keycloak is
unavailable, use the master key from inside the compose network:

```bash
# Management API from inside the litellm container:
docker compose exec litellm sh -c 'curl -s -H "Authorization: Bearer $LITELLM_MASTER_KEY" http://127.0.0.1:4000/model/info'

# LiteLLM UI through an SSH tunnel (on the server: a loopback-only relay into the compose network)
docker run --rm -d --name litellm-breakglass --network keyconnect_default -p 127.0.0.1:14000:4000 \
  alpine/socat tcp-listen:4000,fork,reuseaddr tcp:litellm:4000
# on your workstation:
ssh -L 4000:127.0.0.1:14000 <server>     # then open http://localhost:4000/fallback/login, user admin + master key
                                          # (/ui goes straight to Keycloak SSO: AUTO_REDIRECT_UI_LOGIN_TO_SSO)
docker stop litellm-breakglass            # on the server, when done
```

Changes made this way to KeyConnect-managed teams, keys or deployments are reverted by the reconcile job; use
break-glass for diagnosis and emergency blocking only.

## 9. Local staging

To try the production stack on your own machine (macOS or Linux with Docker), `ops/staging.sh` runs
`compose.yaml` + `compose.prod.yaml` + `compose.staging.yaml` as project `keyconnect-staging` (own volumes, own
images) under `kc.localhost`, which browsers and curl resolve to 127.0.0.1:

| Host | URL |
|---|---|
| Web app and sign-in | `https://kc.localhost:8443` |
| LiteLLM admin (gate) | `https://gateway.kc.localhost:8443` |
| Keycloak admin (gate) | `https://kcadmin.kc.localhost:8443/auth/admin/keyconnect/console/` |

Differences from production: images are built from your checkout and tagged as release `0.0.0`; the installers
image is empty; TLS comes from Caddy's internal CA (`KEYCONNECT_TLS_LOCAL_CERTS=local_certs`, never ACME); only
`127.0.0.1:8443` is published (`KC_STAGING_PORT`; host 443 is often taken, e.g. by Tailscale) and `KEYCONNECT_HTTPS_PORT=8443` puts
the port into every public URL. Leave `KEYCONNECT_HTTPS_PORT` unset in production. Secrets (`.env`, generated on
first start), the backup identity, backups and the config directory live in `~/.keyconnect-staging`
(`KC_STAGING_DIR`).

```bash
ops/staging.sh up            # build, start, wait healthy (first start takes several minutes)
ops/staging.sh ca            # writes ~/.keyconnect-staging/root.crt
# optional, drops the browser warning (macOS; Linux: copy to /usr/local/share/ca-certificates + update-ca-certificates)
sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain ~/.keyconnect-staging/root.crt
```

Create the first admin as in section 2, with `ops/staging.sh` in place of `docker compose` and the password from
`~/.keyconnect-staging/.env`:

```bash
kc() { ops/staging.sh exec -T keycloak /opt/keycloak/bin/kcadm.sh "$@"; }
kc config credentials --server http://localhost:8080/auth --realm master \
  --user bootstrap-admin --password "$(sed -n 's/^KC_BOOTSTRAP_ADMIN_PASSWORD=//p' ~/.keyconnect-staging/.env)"
# then the remaining `kc ...` lines of section 2 unchanged
```

Sign in at `https://kc.localhost:8443`, create a key under API access and point a tool at
`https://kc.localhost:8443/v1`. Tools that do not use the system trust store need the CA, e.g.
`NODE_EXTRA_CA_CERTS=~/.keyconnect-staging/root.crt pi` or `SSL_CERT_FILE=...` for Python.

The desktop app offers "KeyConnect on this computer" on its first Server step once the CA is trusted by the OS (it
checks only `https://kc.localhost:8443`; an untrusted or expired certificate shows nothing). It resolves
`kc.localhost` to 127.0.0.1 itself for that check; if the app cannot reach the server after "Use it" (a system
whose resolver does not map `*.localhost` to loopback, e.g. some Windows setups), add `127.0.0.1 kc.localhost` to
the hosts file. After staging was stopped for days, Caddy may serve an expired certificate until
`ops/staging.sh restart proxy`.

```bash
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
   npm manifests and lockfiles, pyprojects, uv.lock, `__version__`, openapi.json, `ops/.env.example`; Python
   locations take the PEP 440 form of a pre-release) and adds a `## X.Y.Z (date)` CHANGELOG section from the commit
   subjects since the previous tag (a section you wrote before tagging is kept);
3. commits that as `release X.Y.Z: version stamp [skip ci]` (github-actions[bot]; no commit if nothing changed)
   and moves the tag to the stamp commit;
4. builds, checks, signs and publishes exactly that commit (the rest of the release, sections above); a stable
   version becomes the repository's Latest release, a pre-release never does;
5. only after the release is published (last job `branches`): fast-forwards `master` to the stamp commit (a merge
   when master has its own commits) and merges `master` back into `develop` (`--no-ff`, `[skip ci]`). A failed or
   cancelled run moves no branch.

Re-running a failed run stamps nothing twice (the stamp commit is deterministic; an already-stamped tag is reused).
GITHUB_TOKEN cannot move `master` over commits that change `.github/workflows/`: then either add a repository
secret `RELEASE_PUSH_TOKEN` (fine-grained token, contents + workflows write) or push master yourself
(`git push origin vX.Y.Z^{commit}:master`) and re-run. Pull `develop` after a release (CI merged into it).

Dry run (no tag, no commit, no push, no release; each job stamps only its own workspace, so it builds what the tag
would): `gh workflow run release.yml --ref develop -f dry_run=true -f version=X.Y.Z`.
