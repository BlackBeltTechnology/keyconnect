# First admin

Make your own account the first realm admin, then create the first group in the KeyConnect workspace.

## 1. Set the first admin's email

Before you start the stack, set the email you will sign in with in `setup.toml`:

```toml
KEYCONNECT_FIRST_ADMIN_EMAIL = "alice@example.org"
```

## 2. Sign up and verify

1. Open `https://<domain>` and sign up with that email.
2. Verify the email from the message Keycloak sends.
3. Optionally add a passkey when KeyConnect offers it (**Not now** skips it). See [Signing in](../passkeys.md).

The first verified sign-in with `KEYCONNECT_FIRST_ADMIN_EMAIL` gets the realm admin role, once. The grant is audited.
No Keycloak console steps are needed: KeyConnect owns people, groups and roles.

## 3. Create the first group

1. Open the LiteLLM admin site at `https://gateway.<domain>` and sign in.
2. Open the **KeyConnect** workspace. On a fresh install it shows **Welcome to KeyConnect**: enter a group name, for
   example `team`, and select **Create group**. You join it.
3. **People** opens. Select **Add people**: add one person with their email and a temporary password, or make an
   invite link for the whole team.

Later, appoint group admins on **Groups**; they add their own people from the web client's **My group** page.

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

- Make group admins from the **Groups** page, then ask them to add their own people. See
  [For group admins](../group-admins/index.md).
- Send members to [For members](../members/index.md).
