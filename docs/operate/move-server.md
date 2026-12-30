# Move to a new server

There are two ways to move KeyConnect.

- **Full copy:** the new server is the old one. People keep their sign-in, API keys and accounts.
- **Settings only:** the new server starts empty, with the same groups and settings. People join again.

## What each way keeps

| | Full copy | Settings only |
|---|---|---|
| Groups and their sharing limits | Yes | Yes |
| Spare order of a group | Yes | Yes, without the people in **Try first** |
| Longest invite link lifetime | Yes | Yes |
| Model short names and model timeouts | Yes | Yes |
| API keys shared with all groups | Yes | Yes, with your key files. See the note below |
| People, group admins, passwords, passkeys | Yes | No |
| People's KeyConnect API keys | Yes | No |
| Connected accounts of people and groups | Yes | No |
| Gifts and asks | Yes | No |
| Usage figures and audit log | Yes | No |
| Route settings and extra headers | Yes | No |
| LiteLLM's own settings (guardrails, MCP servers) and logs | Yes | No |

!!! note "Shared providers in the settings file"
    A shared sign-in is not exported: sign in again on the new server. A provider that needs more than one secret is not exported either: add it in the admin site. The exported file lists both at its top.

The commands below use the `single-host` example, the setup in `/etc/keyconnect/single-host` and the project name `keyconnect`.

## Full copy

Keep the same public URL (`KEYCONNECT_PUBLIC_URL`). Passkeys belong to the domain, so they only work on the same one. A new URL also signs out every desktop app.

### On the old server

1. Stop the services that change data. The database and the backup service keep running.

    ```bash
    docker compose -p keyconnect stop proxy litellm keyconnect-api keycloak
    ```

2. Take a last backup.

    ```bash
    /opt/keyconnect/deploy.sh backup /etc/keyconnect/single-host/setup.toml
    ```

3. Copy the backup files out of the backup service. If you set `KEYCONNECT_BACKUP_PATH`, take that folder instead.

    ```bash
    docker compose -p keyconnect cp backup:/backups ./backups
    ```

4. Copy these to the new server:

    - the `backups` folder
    - the whole setup folder `/etc/keyconnect`, with `.env`, `config/` and `_shared/`
    - your own certificate files, if they are stored elsewhere

`.env` holds the keys that decrypt your data. Send it over a safe channel. You also need the backup key `keyconnect-backup.key` from your own computer.

If you use your own Postgres (`external-postgres`), KeyConnect makes no backups. See [Your own Postgres](#your-own-postgres).

### On the new server

1. Install the same release as on the old server: [Install](../get-started/install.md), sections 1 and 2. Do not copy a new example. Put your copied `/etc/keyconnect` in place.
2. Point the DNS records of `<domain>` and `gateway.<domain>` to the new server.
3. Start the stack once. It is empty at this point.

    ```bash
    cd /etc/keyconnect/single-host
    /opt/keyconnect/deploy.sh up setup.toml
    ```

4. Copy `keyconnect-backup.key` to the server.
5. Restore with the commands under "Restore for real" in [Restore and restore check](../deploy.md#7-restore-and-restore-check). Set `B` to the full path of your `backups` folder and `TS` to the time in the newest file names (`ls backups`). Put your own project name and setup path in the commands if they differ.
6. Delete `keyconnect-backup.key` from the server.
7. Sign in and check **Health** in the KeyConnect workspace.

Keep the old server stopped. Remove it when you are sure.

### What is not copied

The backup holds the three databases (KeyConnect, LiteLLM, Keycloak). Redis is not in it. KeyConnect fills its own Redis again from the database when it starts. Lost are only short-lived things:

- which account each running conversation was using, so its next request picks an account again
- LiteLLM's routing state and rate limit counters

The server also gets new TLS certificates.

## Your own Postgres

People, API keys and accounts are in the databases, not in `seed.yaml`. A new server that uses the same databases has the same people. It ignores `seed.yaml`, because the groups are already there.

The new server needs all of these:

- **All three databases:** `keycloak` (sign-in, passwords, passkeys), `keyconnect` (groups, connected accounts, gifts, audit log) and `litellm` (API keys, request logs).
- **The same `.env`:** `KEYCONNECT_ENCRYPTION_KEY` decrypts the connected accounts and `LITELLM_SALT_KEY` the provider keys in LiteLLM. With new values this data cannot be read. The database passwords and Keycloak client secrets must also match.
- **The same public URL.** Passkeys only work on the same domain.
- **The same release or a newer one.** A newer release upgrades the databases. To go back, you need a backup.

| The new server gets | Result |
|---|---|
| The databases and the same `.env` | The same server, with its people |
| The databases and a new `.env` | Stored accounts and keys cannot be read |
| Empty databases and `seed.yaml` | The same groups and settings, no people |

1. Stop the old server. Two servers on the same databases renew the same account sign-ins and can sign each other out.
2. Back up the three databases with your own tools. Try the move with a copy of them first.
3. Copy the setup folder `/etc/keyconnect`, with `.env`, to the new server.
4. If the databases moved too, change the four `db.*` addresses in `setup.toml`. The roles they need are in [Your Postgres](../deploy.md#your-postgres).
5. Point the DNS records to the new server and run `deploy.sh up`.

## Settings only

1. On the old server, export the settings.

    ```bash
    docker compose -p keyconnect exec -T keyconnect-api /venv/bin/python -m keyconnect_api.jobs settings-export > seed.yaml
    ```

    The file holds no people, accounts, keys or usage.

2. On the new server, follow [Install](../get-started/install.md). Before the first `deploy.sh up`, save the file as `config/seed.yaml` in your setup folder.
3. For each shared provider, make the file named by `keyFile` in the same folder. Put only the API key in it.

    With several KeyConnect servers, only a server that has the settings folder connects the shared providers from the file. The others wait.

4. Make the key files readable for the container user id 10001.

    ```bash
    sudo chown 10001 config/*.key && sudo chmod 400 config/*.key
    ```

5. Run `deploy.sh up`. The file is read until the server has its first group. A mistake stops the start, and the keyconnect-api log names it.
6. Make the [first admin](../get-started/first-admin.md). Then invite people again.
