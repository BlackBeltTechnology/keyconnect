# First admin

Make your own account the first realm admin, then create the first group in the KeyConnect workspace.

## 1. Set the first admin's email

Before you start the stack, set the email you will sign in with in `setup.toml`:

```toml
KEYCONNECT_FIRST_ADMIN_EMAIL = "alice@example.org"
```

## 2. Make your account

Keycloak sends no mail, so you make the first admin's account on the server. Run this after `deploy.sh up`:

```bash
docker compose -p keyconnect exec keyconnect-api /venv/bin/python -m keyconnect_api.jobs admin-password
```

It uses the email in `KEYCONNECT_FIRST_ADMIN_EMAIL` and prints the address to sign in at, the email and a temporary password. The password is not shown again.

1. Open the printed address and sign in with the email and temporary password.
2. Choose your own password.
3. Optionally add a passkey when KeyConnect offers it (**Not now** skips it). See [Signing in](../passkeys.md).

The first sign-in with that email gets the realm admin role while there is no active realm admin. The grant is audited. No Keycloak console steps are needed.

### Lost password or second check

Run the same command again. It prints a new temporary password for that admin. Passkeys and the authenticator app stay.

If the passkey or authenticator app is lost too, add `--lost-second-check`. It removes them, and the next sign-in sets up a new one:

```bash
docker compose -p keyconnect exec keyconnect-api /venv/bin/python -m keyconnect_api.jobs admin-password --lost-second-check
```

For another realm admin, give their email: `... jobs admin-password bob@example.org`.

If someone signed up with that email and it is not confirmed, the command stops. Add `--replace` to delete that account and make a new one.

## 3. Create the first group

1. Open the LiteLLM admin site at `https://gateway.<domain>` and sign in.
2. Open the **KeyConnect** workspace. On a fresh install it shows **Welcome to KeyConnect**: enter a group name, for
   example `team`, and select **Create group**. You join it. If your groups came from `config/seed.yaml`, choose yours
   under **Your group** and select **Join group**.
3. **People** opens. Select **Add people**: add one person with their email and a temporary password, or make an
   invite link for the whole team.

Later, appoint group admins on **Groups**. They invite their own people from the web client's **My group** pages.

## 4. Sign in

Realm admins confirm a second check on the LiteLLM admin site: your passkey, or, after a password, a code from an
authenticator app. Without a passkey, the first sign-in to `https://gateway.<domain>` asks you to set up an
authenticator app (entry "KeyConnect (&lt;domain&gt;)", one code). After that the code is asked about once a month
(`KEYCONNECT_ADMIN_CHECK_DAYS`, default 30), in any browser. Members and group admins never get a code.

## Where admins work from now on

| Task | Where |
|---|---|
| People, groups, home groups, roles, suspensions | KeyConnect workspace, `https://gateway.<domain>`. See [The KeyConnect plugin](../admins/plugin.md). |
| Accounts, routing, sharing rules, group admins, audit | KeyConnect workspace, `https://gateway.<domain>`. See [The KeyConnect plugin](../admins/plugin.md). |
| LiteLLM's own features (logs, guardrails, MCP servers) | LiteLLM admin site, **AI Gateway** workspace. See [LiteLLM and KeyConnect](../admins/litellm.md). |

!!! note "At most 5 LiteLLM admin seats"
    LiteLLM's admin site admits the first 5 admins, in the order the role was granted. A sixth admin can use the
    KeyConnect workspace only through the plugin pages, but sees "LiteLLM admin seats are full" on the LiteLLM pages.

## Next steps

- Make group admins from the **Groups** page, then ask them to invite their own people. See
  [For group admins](../group-admins/index.md).
- Send members to [For members](../members/index.md).
