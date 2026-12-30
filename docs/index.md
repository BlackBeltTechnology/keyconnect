---
hide:
  - navigation
---

# KeyConnect

KeyConnect lets a team share its AI subscriptions. Connect your Claude, ChatGPT, Gemini, Copilot and Kimi subscriptions or API keys once;
every member gets one API key that works in pi, Codex, Claude Code or any SDK, and each request goes to an account
that has room. It runs on **unmodified LiteLLM** and never drops a message silently.

<div class="grid cards" markdown>

-   :material-rocket-launch: **Get started**

    ---

    What KeyConnect is, the words it uses, and how to install your first server.

    [:octicons-arrow-right-24: Get started](get-started/index.md)

-   :material-account: **Members**

    ---

    Create an API key, set up your tools, install the desktop app, share and ask for quota.

    [:octicons-arrow-right-24: For members](members/index.md)

-   :material-account-group: **Group admins**

    ---

    Add people to your group, invite others, and set the order spare tokens are used in.

    [:octicons-arrow-right-24: For group admins](group-admins/index.md)

-   :material-shield-account: **Admins**

    ---

    The KeyConnect plugin inside the LiteLLM admin site: routing, accounts, groups and oversight.

    [:octicons-arrow-right-24: For admins](admins/index.md)

-   :material-server: **Operations**

    ---

    Deploy, upgrade, back up, restore and run KeyConnect behind your own proxy.

    [:octicons-arrow-right-24: Deploy and operate](deploy.md)

-   :material-transit-connection-variant: **LiteLLM**

    ---

    What stays in LiteLLM's own admin pages, what KeyConnect manages, and where LiteLLM's docs help.

    [:octicons-arrow-right-24: LiteLLM and KeyConnect](admins/litellm.md)

</div>

## How it fits together

```mermaid
flowchart LR
  T[Your tools<br/>pi, Codex, Claude Code, SDKs] -->|one API key| E[Edge<br/>TLS]
  E -->|/v1/*| L[LiteLLM<br/>+ KeyConnect plugin]
  E -->|web workspace| A[keyconnect-api]
  L <-->|routing state| R[(Redis)]
  A --> K[Keycloak<br/>sign-in, groups]
  A --> P[(Postgres)]
  L -->|best account with room| S[Claude, ChatGPT,<br/>Gemini, Copilot accounts]
```

People sign in with Keycloak. Members use the **web workspace** and the **desktop app**; realm admins also use the
**LiteLLM admin site**, where KeyConnect adds its own workspace next to LiteLLM's.
