# Deploying KeyConnect

KeyConnect runs as one Docker Compose stack on one server, configured by one `ops/.env` with a pinned
`KEYCONNECT_VERSION` (design D16). This guide covers install, first admin, upgrade, rollback, backups and restore
checks, operator alerts and break-glass access.

## 1. Requirements

- A Linux server (amd64 or arm64) with Docker Engine 25+ and the Compose plugin 2.24+, 4 vCPU / 8 GB RAM.
- A domain you control, `<domain>` below. Three DNS `A`/`AAAA` records pointing at the server:
  `<domain>`, `gateway.<domain>`, `kcadmin.<domain>`.
- Inbound TCP 80 and 443 (and UDP 443 for HTTP/3). Nothing else is published. Caddy obtains the three TLS
  certificates automatically (ACME) on first start; port 80 must be reachable for that.
- `cosign` on the server is optional (`ops/upgrade.sh` falls back to the cosign container image).
- On your workstation: `age` (`age-keygen`) for the backup key pair.

## 2. Install

```bash
git clone https://github.com/keyconnect/keyconnect.git && cd keyconnect
git checkout v<version>                       # the release you deploy; ops/ must match KEYCONNECT_VERSION
cp ops/.env.example ops/.env && chmod 600 ops/.env
```

Edit `ops/.env`:

| Line | Value |
|---|---|
| `KEYCONNECT_VERSION` | The release, e.g. `0.9.0` (no `v`). |
| `KEYCONNECT_DOMAIN` | `<domain>`. Nothing in the images is tied to a domain. |
| every `CHANGE_ME` | `openssl rand -hex 24` (a different value each). |
| `KEYCONNECT_ENCRYPTION_KEY` | `k1:` followed by `openssl rand -base64 32`. Encrypts provider tokens; losing it loses every connected account. |
| `BACKUP_AGE_RECIPIENT` | The public key printed by `age-keygen -o keyconnect-backup.key` **on your workstation**. Keep `keyconnect-backup.key` off the server. |
| `KEYCONNECT_ALERT_WEBHOOK_URL` | Optional: operator alert webhook (see section 6). |
| `BACKUP_PATH` | Optional: host directory for dumps, default `/var/backups/keyconnect`. |
| `KEYCONNECT_MIN_APP_VERSION` | Optional: desktop apps below it must update (HTTP 426). |

`COMPOSE_FILE=compose.yaml:compose.prod.yaml` (already in the template) makes every `docker compose` command in
`ops/` use the production stack: released images from `ghcr.io/keyconnect`, TLS for the three hosts, health
checks every 10 s.

Verify and start:

```bash
cd ops
KEYCONNECT_VERSION=$(sed -n 's/^KEYCONNECT_VERSION=//p' .env)
for i in api litellm keycloak backup installers; do
  cosign verify ghcr.io/keyconnect/keyconnect-$i:$KEYCONNECT_VERSION \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    --certificate-identity-regexp '^https://github\.com/keyconnect/keyconnect/\.github/workflows/release\.yml@refs/tags/v'
done
docker compose up -d --wait
docker compose ps        # 8 services healthy; migrate, model-map-init, installers-init exited 0
```

Start order is enforced by Compose: Postgres, then `migrate` (KeyConnect schema) and `model-map-init` (LiteLLM cost
map of the pinned digest), then keyconnect-api, then LiteLLM (it needs the served map) and Keycloak, then the proxy.
`installers-init` copies the release's installers into the `downloads` volume.

Open `https://<domain>`; the sign-in page is Keycloak's at `https://<domain>/auth/realms/keyconnect`.

## 3. First admin (bootstrap)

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

## 4. Upgrade

1. Change `KEYCONNECT_VERSION` in `ops/.env` (by hand, or merge the Renovate pull request in your deployment
   repository) and check out the matching tag of this repository (`git checkout v<version>`).
2. Run `ops/upgrade.sh`. It verifies the cosign signature of every KeyConnect image of that version, takes a
   Postgres backup with the running `backup` service, pulls and restarts (`up -d --wait`; `migrate` finishes before
   keyconnect-api starts). If a signature does not verify or the backup fails (for example a full backup path),
   it stops before pulling and the running version stays as it is. KeyConnect has no admin updates page.
3. Keycloak imports the shipped realm only on first start. Realm settings added in later versions (flows,
   policies, clients, roles, required actions; for example the password policy and brute force detection of the
   security review 14.2 fixes, or the passkey policy and step-up flow) reach an existing realm by themselves: on
   every `up` the one-shot `realm-sync` service (keycloak-config-cli, pinned by digest) applies
   `ops/keycloak/realm/keyconnect-realm.json` after Keycloak is healthy, and the proxy starts only after it
   succeeded. It never deletes users, groups or anything that is not in the file, and an unchanged file changes
   nothing. If it fails, `docker compose logs realm-sync` names the setting. A setting you changed by hand in the
   console that the file also sets is reset to the file's value on the next `up`.

Desktop apps update themselves from `https://<domain>/updates/latest.json` (signed update files); raise
`KEYCONNECT_MIN_APP_VERSION` to force older apps to update.

### Automated deploy (release, then deploy)

The order is always **release, then deploy**. `.github/workflows/deploy.yml` runs after every successful
`release` run (and by hand: Actions > deploy > Run workflow, optional `version`, default the newest release) in
the protected GitHub environment `production`. Today it only resolves the version and verifies the cosign
signature of every release image (`keyconnect-{api,litellm,keycloak,backup,installers}`, by digest, against this
repository's `release.yml` identity), then reports "Deploy to Hetzner: not configured (TODO)".

Planned (TODO): on the Hetzner server cluster, node by node over SSH: pull the images by digest, run
`ops/upgrade.sh` with the new `KEYCONNECT_VERSION` (steps 1-2 above), health-check (`/api/public/config`, LiteLLM
`/ready`), and roll the node back (section 5) on any failure. Secrets it will need in `production`:
`HETZNER_SSH_KEY`, `HETZNER_SSH_KNOWN_HOSTS`, `HETZNER_HOSTS`, `HETZNER_SSH_USER`, `HETZNER_OPS_DIR`,
`GHCR_PULL_TOKEN` (the images are private packages of the GitHub organisation; registry
`ghcr.io/blackbelttechnology`, set `KEYCONNECT_REGISTRY` and `KEYCONNECT_COSIGN_IDENTITY` in `ops/.env` to match).

## 5. Rollback

KeyConnect migrations are expand/contract: the previous **minor** version runs on the new schema. Read the release
notes first:

- "Set `KEYCONNECT_VERSION` back ... and run `ops/upgrade.sh`": do exactly that.
- "**Rollback: restore the pre-upgrade backup**" (a destructive LiteLLM migration, or a Postgres or Keycloak major
  change): restore the dump `ops/upgrade.sh` took (section 7), then run the previous version.

A rollback by more than one minor version is refused: keyconnect-api exits with "rollback beyond one minor; restore
the backup".

## 6. Backups, alerts and health

- The `backup` service writes encrypted (`age`) `pg_dump` sets of the `litellm`, `keyconnect` and `keycloak`
  databases nightly at `BACKUP_AT` (UTC, default 02:00) into `BACKUP_PATH`, named `<db>-<UTC time>.dump.age`. It
  keeps the 14 newest sets plus the first set of each of the 8 newest earlier ISO weeks. `docker compose exec
  backup /usr/local/bin/backup.sh now` takes one immediately.
- Back up **separately**, off the server: `ops/.env` (all secrets, including `KEYCONNECT_ENCRYPTION_KEY`) and the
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

1. Add a file `compose.replicas.yaml` next to `compose.yaml`, append it to `COMPOSE_FILE` in `ops/.env`
   (`COMPOSE_FILE=compose.yaml:compose.prod.yaml:compose.replicas.yaml`), and define each extra replica under a new
   service name with the release image:

   ```yaml
   services:
     litellm-2:
       extends: { file: compose.yaml, service: litellm }
       build: !reset null
       image: ${KEYCONNECT_REGISTRY:-ghcr.io/keyconnect}/keyconnect-litellm:${KEYCONNECT_VERSION:?}
   ```

2. In `ops/.env` list every replica (space-separated, `<service>:4000`):
   `KEYCONNECT_LITELLM_UPSTREAMS=litellm:4000 litellm-2:4000`. The default is the single `litellm:4000`.
3. `docker compose up -d` (Caddy is recreated with the new list). Caddy checks each upstream's readiness port
   every 2 s and only sends requests to ready replicas.

## 7. Restore and restore check

Check that your latest backup restores (monthly is a good habit; CI runs the same drill monthly):

```bash
ops/restore-check.sh /var/backups/keyconnect ~/keyconnect-backup.key
```

It restores the newest complete set into a throwaway stack (own project `keyconnect-restorecheck`, own volumes,
no network egress, no proxy, no backup service), waits until every service is healthy, checks keyconnect-api,
prints `PASS` or `FAIL` (exit 1) and removes the throwaway stack. The running stack is not touched.

Restore for real (after a failed upgrade that needs it):

```bash
cd ops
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

Create the first admin as in section 3, with `ops/staging.sh` in place of `docker compose` and the password from
`~/.keyconnect-staging/.env`:

```bash
kc() { ops/staging.sh exec -T keycloak /opt/keycloak/bin/kcadm.sh "$@"; }
kc config credentials --server http://localhost:8080/auth --realm master \
  --user bootstrap-admin --password "$(sed -n 's/^KC_BOOTSTRAP_ADMIN_PASSWORD=//p' ~/.keyconnect-staging/.env)"
# then the remaining `kc ...` lines of section 3 unchanged
```

Sign in at `https://kc.localhost:8443`, create a key under API access and point a tool at
`https://kc.localhost:8443/v1`. Tools that do not use the system trust store need the CA, e.g.
`NODE_EXTRA_CA_CERTS=~/.keyconnect-staging/root.crt pi` or `SSL_CERT_FILE=...` for Python.

```bash
ops/staging.sh ps                     # any compose command: ps, logs -f keyconnect-api, ...
ops/staging.sh down                   # stop and free the port; volumes stay
ops/staging.sh down -v                # also delete the staging data (needed after realm changes)
```
