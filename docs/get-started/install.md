# Install

Install KeyConnect on one Linux server from a signed release, using the `single-host` example. Allow about 30 minutes.
For every other setup (your own proxy, managed databases, an offline server), the steps are the same: only the
example you copy changes. See [Choose a setup](#choose-a-setup).

## Before you begin

You need:

- [x] A Linux server (amd64 or arm64), 4 vCPU and 8 GB RAM, with Docker Engine 25 or later and the Compose plugin
  2.24 or later.
- [x] Python 3.11 or later, `openssl` and `sha256sum` on the server.
- [x] A domain you control, written `<domain>` below, and two DNS records pointing at the server:
  `<domain>` and `gateway.<domain>`.
- [x] Inbound TCP ports 80 and 443 open (and UDP 443 for HTTP/3). Port 80 must be reachable so Caddy can obtain
  certificates from Let's Encrypt.
- [x] Read access to the KeyConnect images: `docker login ghcr.io` with a token that can read the organization's
  packages.
- [x] On your own computer: `age` (for the backup key pair).

!!! info "What runs where"
    `<domain>` serves the web workspace, the model API (`/v1`) and sign-in. `gateway.<domain>` is the LiteLLM admin
    site, open only to admins with a second factor. Keycloak has no public admin host.

## 1. Download and verify the release

Every release on GitHub carries the server bundle next to the desktop installers.

```bash
V=0.9.0                                        # the version you install, without "v"
# download keyconnect-server-$V.tar.gz and SHA256SUMS from the release page, then:
sha256sum --ignore-missing -c SHA256SUMS       # every file you downloaded must say OK
```

If the release is GPG-signed, also check the signature:

```bash
gpg --import keyconnect-gpg.asc && gpg --verify keyconnect-server-$V.tar.gz.asc
```

## 2. Unpack the bundle and copy an example

The bundle goes to `/opt/keyconnect`. Your own setup lives in `/etc/keyconnect`, so a newer bundle never
overwrites it.

```bash
sudo mkdir -p /opt/keyconnect /etc/keyconnect && sudo chown "$USER" /opt/keyconnect /etc/keyconnect
tar -xzf keyconnect-server-$V.tar.gz -C /opt/keyconnect --strip-components=1
cp -R /opt/keyconnect/docs/deploy/examples/single-host /opt/keyconnect/docs/deploy/examples/_shared /etc/keyconnect/
cd /etc/keyconnect/single-host
cp .env.example .env && chmod 600 .env
```

## 3. Fill in your settings

=== "setup.toml"

    ```toml
    KEYCONNECT_PUBLIC_URL = "https://<domain>"
    KEYCONNECT_VERSION = "0.9.0"            # the bundle's release.env names it
    KEYCONNECT_FIRST_ADMIN_EMAIL = "alice@example.org"   # the first admin's email
    ```

=== ".env"

    Replace every `CHANGE-ME` with a fresh random value:

    ```bash
    openssl rand -hex 32                            # for each CHANGE-ME secret
    echo "KEYCONNECT_ENCRYPTION_KEY=k1:$(openssl rand -base64 32)"
    ```

    This is for a new install. Upgrading an install that already runs? Keep its `.env`, and set `LITELLM_SALT_KEY` to
    the value of `LITELLM_MASTER_KEY`, not a random one (see [Upgrade](../deploy.md#3-upgrade)).

=== "Backup key (your computer)"

    ```bash
    age-keygen -o keyconnect-backup.key     # run on YOUR computer, not the server
    ```

    Put the printed public key in `.env` as `BACKUP_AGE_RECIPIENT`. Keep `keyconnect-backup.key` off the server:
    you need it to restore a backup.

!!! danger "Keep a copy of .env"
    `KEYCONNECT_ENCRYPTION_KEY` encrypts every connected provider account. If you lose `.env`, every member must
    reconnect their accounts. Store a copy somewhere safe, off the server.

SMTP is optional. KeyConnect uses it only for security notices.

## 4. Write your settings (optional)

A new server can start with your groups, their sharing limits, model short names, timeouts and API keys shared with all groups. Write them in `config/seed.yaml` in your setup folder. Every field in the shipped file has a comment. There is no admin page for this.

1. Edit `config/seed.yaml` before the first `deploy.sh up`.
2. For each shared provider, put only the API key in the file named by `keyFile`, in the same folder.
3. For your own server (`provider: custom_openai`), add its address and prices in dollars per 1 million tokens: `fields: {api_base: https://llm.example.com/v1, input_price_per_1m: 0, output_price_per_1m: 0}`.
4. Make the key files readable for the container user id 10001 (`sudo chown 10001 deepseek.key && chmod 400 deepseek.key`).

The file is read at each start until the server has its first group. After that the admin site owns the values and changes to the file do nothing. A mistake stops the start: `deploy.sh up` prints the file and the wrong field or line. Correct it and run the command again.

Coming from another server? See [Move to a new server](../operate/move-server.md).

Optional settings (alerts webhook, backup path, minimum desktop app version, config directory) are listed in
[Deploy and operate: settings reference](../deploy.md#11-settings-reference-addresses-edge-trust).

## 5. Check and start

```bash
/opt/keyconnect/deploy.sh check setup.toml    # setup, modules, settings, free ports, Docker Compose
/opt/keyconnect/deploy.sh up setup.toml       # starts everything in order, then verifies the edge
/opt/keyconnect/deploy.sh status setup.toml   # every module should be healthy
```

`up` ends by running `verify`, which checks the edge route contract from outside: for example that LiteLLM's
management API and its MCP gateway are not reachable from the internet. If a check fails, the edge is stopped again so nothing unsafe
stays reachable, and the failing rule is named.

!!! tip "See the plan first"
    `deploy.sh plan setup.toml` lists every module, setting (secrets masked) and published port without starting
    anything.

## 6. Open KeyConnect

Open `https://<domain>`. You see the KeyConnect sign-in page. Nobody can sign in yet: create the first admin next.

[:octicons-arrow-right-24: First admin](first-admin.md){ .md-button .md-button--primary }

## Choose a setup

`single-host` suits a server with nothing else on it. If a proxy already owns port 443, or Postgres, Redis or
Keycloak run elsewhere, start from another example instead:

| You have | Use |
|---|---|
| Nothing else on the host, Let's Encrypt | `single-host` |
| Your own certificate files | `own-certs` |
| Traefik on 443 | `behind-traefik` or `traefik-edge` |
| Caddy on 443 | `behind-caddy` or `caddy-edge-import` |
| nginx on 443 | `nginx-edge` |
| A load balancer that ends TLS | `behind-load-balancer` |
| Managed Postgres, Redis or Keycloak | `external-postgres`, `external-redis`, `external-keycloak`, `all-external` |

The [deployment examples](../deploy/examples/README.md) page has a decision chart and every example's README. Any
proxy works if it passes the 12 rules of the edge route contract; `deploy.sh verify` checks them against yours.

## Develop locally

For development you can run the whole stack on your machine, without DNS or certificates:

```bash
git clone <repository> keyconnect && cd keyconnect
uv sync --all-packages --all-groups                    # Python workspace
npm ci --prefix server/web && npm ci --prefix client   # web client, desktop app tooling
ops/dev-env.sh                                         # writes ops/.env with random development secrets
ops/test-stack.sh 0 up --build                         # the stack on http://localhost:8480
```

[Local staging](../deploy.md#9-local-staging) runs the same stack over HTTPS at `https://kc.localhost:8443`.

## Next steps

- [First admin](first-admin.md): create your admin account and first group.
- [Deploy and operate](../deploy.md): upgrades, backups, restore checks, alerts and break-glass access.
