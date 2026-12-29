# Get started

This section takes you from nothing to a working KeyConnect server with its first admin.

1. **Learn the words.** [Concepts](concepts.md) explains groups, accounts, gifts, spare tokens and the queue in five
   minutes.
2. **Install a server.** [Install](install.md) walks through the `single-host` setup: one Linux server, Docker, two
   DNS names.
3. **Create the first admin.** [First admin](first-admin.md) creates your own admin account and the first group.
4. **Invite your team.** Point members to [For members](../members/index.md).

Already running KeyConnect on another server? See [Move to a new server](../operate/move-server.md).

!!! tip "Just trying it out?"
    Developers can run a full local stack with one command: see
    [Develop locally](install.md#develop-locally).

## Who uses what

| Person | Role in KeyConnect | Uses |
|---|---|---|
| Member | none (home group, or ask-only groups) | Web workspace (`https://<domain>`), desktop app |
| Group admin | group admin of their home group | The above, plus **My group** pages in the web workspace |
| Admin | realm admin | The above, plus the KeyConnect workspace in the LiteLLM admin site (`https://gateway.<domain>`) |
| Operator | shell access to the server | `deploy.sh`, backups, upgrades |
