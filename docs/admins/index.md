# For admins

Realm admins (the `keyconnect-admin` role) run KeyConnect from the **LiteLLM admin site**. KeyConnect owns people,
groups, memberships and roles; Keycloak only signs people in. The admin site sits behind KeyConnect's admin sign-in,
which asks realm admins for a second check (a passkey, or a code from an authenticator app) at most once every 30
days.

## Open the LiteLLM admin site

1. Go to `https://gateway.<domain>`.
2. Sign in with your KeyConnect account: your passkey, or your password. With a password, the first time Keycloak
   asks you to set up an authenticator app (entry "KeyConnect (&lt;domain&gt;)", one code); after that it asks for one
   code about once a month (`KEYCONNECT_ADMIN_CHECK_DAYS`, default 30), in any browser. See [Signing in](../passkeys.md).
3. The first time, the site opens in the **KeyConnect** workspace. To see LiteLLM's own pages, open the workspace
   switcher at the top left and choose **AI Gateway**. The site remembers your last choice in this browser.

![The workspace switcher with AI Gateway, KeyConnect, Chat (off) and Moyai](../assets/screens/switcher.png){ loading=lazy }
*The workspace switcher. **KeyConnect** is the plugin; **AI Gateway** is LiteLLM's own admin pages.*

| Workspace | What it is for |
|---|---|
| **KeyConnect** | Everything KeyConnect owns: routing, accounts, keys, groups and rules, gifts, audit. See [The KeyConnect plugin](plugin.md). |
| **AI Gateway** | LiteLLM's own features: logs, guardrails, MCP servers, the theme. Pages for data KeyConnect owns are read-only. See [LiteLLM and KeyConnect](litellm.md). |
| **Chat** | Switched off. |
| **Moyai** | Not used by KeyConnect. |

!!! note "At most 5 LiteLLM admin seats"
    The LiteLLM admin site admits the first 5 realm admins, in the order the role was granted. Others see "LiteLLM
    admin seats are full" there and use the KeyConnect workspace only where it is open to them.

## There is no Keycloak admin console for admins

People, groups and roles are managed in the KeyConnect workspace. Keycloak's own console is reachable only from the
internal network, for operators in a break-glass situation (see [Deploy and operate](../deploy.md#8-break-glass-access-to-litellm)).
There is no `kcadmin` host.

## Common tasks

| I want to | Go to |
|---|---|
| Find out why someone's request was refused | KeyConnect > [Health](plugin.md#requests), **Requests in the last 7 days** |
| Stop an account from being used | KeyConnect > [Accounts](plugin.md#accounts), **Pause for everyone** |
| Revoke a lost key | KeyConnect > [People](plugin.md#api-keys), **API keys**, or [People](plugin.md#people) to revoke all of one person's keys |
| Pause a provider during an outage | KeyConnect > [Accounts](plugin.md#accounts), **Pause** next to the provider |
| Change a group's sharing limits | KeyConnect > [Groups](plugin.md#groups) |
| Make someone a group admin | KeyConnect > [Groups](plugin.md#groups), the role on the person's row |
| Check whether the gateway is healthy | KeyConnect > [Health](plugin.md#health) |
| Add a person or a group | KeyConnect > [People](plugin.md#people) (place them in a group) or [Groups](plugin.md#groups), **New group** |
| Suspend someone who left | KeyConnect > [People](plugin.md#people), **Suspend access** |
| See who changed what | KeyConnect > [Audit log](plugin.md#audit-log) |
| See usage | KeyConnect > **Usage** (opens the web client's metrics) |
| Look at request logs, add a guardrail | AI Gateway, see [LiteLLM and KeyConnect](litellm.md) |
| Deploy, upgrade, back up | [Deploy and operate](../deploy.md) |
