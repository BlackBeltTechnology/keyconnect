# LiteLLM and KeyConnect

KeyConnect runs on an **unmodified** LiteLLM. This page explains which parts of LiteLLM's admin site you still use,
which ones KeyConnect manages, and where LiteLLM's own documentation helps.

## How KeyConnect uses LiteLLM

KeyConnect never forks or patches LiteLLM. It uses LiteLLM's extension points only:

- A **plugin** for routing and quota (a LiteLLM custom logger and router hooks) decides which account serves each
  request.
- **keyconnect-api** keeps LiteLLM in line with KeyConnect: it creates the virtual keys, teams and account
  deployments, and every 5 minutes puts back anything changed by hand.
- A **UI plugin** adds the **KeyConnect** workspace to LiteLLM's admin site, using LiteLLM's own plugin mechanism.

LiteLLM is updated with KeyConnect releases: a server never updates it by itself. Each new LiteLLM version runs the
conformance suites before a release carries it, so a LiteLLM release that breaks an extension point is caught before it
reaches you.

## Who owns what

One owner per thing, so two admin pages never fight over the same data.

| Thing | Owner | Change it in |
|---|---|---|
| People, groups, roles | Keycloak | Keycloak console |
| Sharing rules | Keycloak (stored on the group) | KeyConnect > **Groups** |
| Virtual keys and their limits | KeyConnect | Web workspace (members) or KeyConnect > **Keys** (revoke) |
| Teams (one per group) | KeyConnect | Nothing to change: they follow the groups |
| Accounts (LiteLLM deployments) | KeyConnect | Desktop app (owners); KeyConnect > **Accounts** (pause) |
| Budgets, access groups, model access | KeyConnect | Follows the accounts; see **Models** |
| Aliases, fallbacks within one provider family | LiteLLM | AI Gateway |
| Guardrails, MCP servers, cache, logs, the theme | LiteLLM | AI Gateway |
| UI and SSO settings | Git (`config.yaml`) | A pull request, not the admin site |

## What happens in AI Gateway

**AI Gateway** in the workspace switcher is LiteLLM's own admin site, unchanged.

![LiteLLM's AI Gateway home page](../assets/screens/ai-gateway.png){ loading=lazy }

- **Pages for LiteLLM features** (Logs, Guardrails, MCP Servers, Playground, Policies and others) work as usual.
  LiteLLM's MCP servers are for realm admins on this site only: on `https://<domain>` the MCP paths answer 404, and a
  model request with an MCP tool the gateway would run (`"server_url": "litellm_proxy"`) is refused with "MCP tools
  run by the gateway are for admins only".
- **Pages for KeyConnect data** (Virtual Keys, Teams, Internal Users, Models, Access Groups, Budgets) still show the
  data, but saving is refused with:

    > **Managed by KeyConnect: change this in the KeyConnect workspace**

    Nothing reaches LiteLLM. The refusal is listed in KeyConnect > [Health](plugin.md#health)
    with your name. One exception: pausing a deployment still works and counts as **Pause for everyone**.

- **Chat** is switched off (greyed out in the switcher). **Moyai** is not used by KeyConnect; if someone connects it
  anyway, the key it creates is blocked within 5 minutes and an alert is raised.
- **Aria Agent** (++cmd+j++) can read, but cannot change KeyConnect data: its saves are refused like yours.

!!! tip "Why not hide those LiteLLM pages?"
    Hiding them would mean changing LiteLLM's code, which KeyConnect never does so that updates stay safe. The
    KeyConnect workspace has a page for each of these tasks instead.

## Changes made in LiteLLM anyway

If something KeyConnect owns changes in LiteLLM (for example through the master key during break-glass access),
KeyConnect's **reconcile** puts it back within 5 minutes and writes an audit row. If an admin was active on the
LiteLLM admin site within 2 minutes before the change, the audit row names them; otherwise it says "unknown admin
(LiteLLM admin site)".

| Change in LiteLLM | What KeyConnect does |
|---|---|
| A KeyConnect key's limits or team edited | Restored |
| A key deleted | Marked revoked; not recreated |
| A key or team created outside KeyConnect | Blocked, audited, alert raised |
| An account deployment deleted | Recreated and paused by an admin ("Paused by an admin"); its login stays, gifts pause. Set `kc_status` back to `active` to resume it; the owner can disconnect it. KeyConnect never disconnects an account by itself |
| An account deployment's timeouts or extra headers edited | Restored to the route's settings from the plugin's [Models](plugin.md#models) page |

## LiteLLM documentation

These LiteLLM pages are useful for the parts LiteLLM owns. KeyConnect pins a specific LiteLLM version, so some
features in the latest docs may not be in your version yet.

| Topic | LiteLLM docs |
|---|---|
| The admin UI | [Admin UI](https://docs.litellm.ai/docs/proxy/ui) |
| Request logs and logging callbacks | [Logging](https://docs.litellm.ai/docs/proxy/logging) |
| Metrics for Prometheus | [Prometheus](https://docs.litellm.ai/docs/proxy/prometheus) |
| Guardrails | [Guardrails quick start](https://docs.litellm.ai/docs/proxy/guardrails/quick_start) |
| MCP servers | [MCP overview](https://docs.litellm.ai/docs/mcp) |
| `config.yaml` reference | [Proxy config](https://docs.litellm.ai/docs/proxy/configs) |
| How LiteLLM's hooks work (for contributors) | [Call hooks](https://docs.litellm.ai/docs/proxy/call_hooks) |

!!! warning "Pages that do not apply"
    LiteLLM's docs on [virtual keys](https://docs.litellm.ai/docs/proxy/virtual_keys),
    [team-based routing](https://docs.litellm.ai/docs/proxy/team_based_routing) and
    [cost tracking](https://docs.litellm.ai/docs/proxy/cost_tracking) describe features KeyConnect manages for you.
    Use the KeyConnect workspace for those instead.

## Related

- [The KeyConnect plugin](plugin.md)
- [For admins](index.md)
- [Deploy and operate: break-glass access to LiteLLM](../deploy.md#8-break-glass-access-to-litellm)
