# Connect your tools

Create an API key in the web workspace, then point your coding tool at KeyConnect with the key and the base URL.

## Sign in to the web workspace

1. Open your KeyConnect address in a browser: `https://<domain>`.
2. Sign in on the Keycloak page. You can use your email and password or a passkey.
3. The workspace opens on **Usage** under **Metrics**.

Every page needs a signed-in session. A new person gets an account through an [invite link](../group-admins/index.md#invite-a-person) or from a realm admin. To add a passkey, see [Signing in](../passkeys.md).

## Create an API key

1. Open **API access** in the sidebar.
2. Click **New key**.
3. Enter a **Name**.
4. Click **Create key**.
5. Copy the key from the **Key created** message.

!!! warning "The secret is shown once"
    The full key starts with `sk-kc-`. KeyConnect shows it once: "Copy it now, it won't be shown again." Afterwards the page shows only the key prefix.

Each submit creates one key. **Create key** is disabled and reads "Creating…" while the request runs, so a double click does not create two keys.

Key names are unique per user. The comparison ignores case, so `boti2` and `Boti2` clash. If a name is taken, the dialog shows "You already have a key with this name." Pick another name.

Each key allows 120 requests per minute and 8 requests at the same time.

The key list shows each key's name, prefix, models, last used and status (**Active** or **Suspended**).

## Approve a tool sign-in

Some tools (the pi package) sign in through your browser instead of a pasted key. The tool shows a short code such as
`WDJB-MJHT` and the address `https://<domain>/device`.

1. Open the address and sign in if asked. The page never fills in the code from a link: type the code your tool
   shows.
2. Check what is shown: the tool and computer ("pi on work-laptop"), when and from which address the sign-in started.
   **Only approve if you started this sign-in yourself, in a tool on your own computer.**
3. Click **Approve**. The tool receives a new API key once and finishes signing in. **Deny** ends the sign-in.

Codes are valid 10 minutes and work once. After 10 wrong codes in a minute the page asks you to wait a minute.

## Set up a tool

Use the base URL `https://<domain>/v1`. The **API access** page has a **Copy base URL** button. Your key is `sk-...`.

!!! tip "Copy the exact snippet from the API access page"
    Under **Set up a tool**, the page shows each tool's snippet with where the setting lives and a **Copy** button. Use that snippet. The examples below show the shape only.

KeyConnect never edits files on your computer. You paste the snippet yourself.

=== "pi"

    Use the KeyConnect pi package:

    ```bash
    pi install npm:@blackbelt-technology/pi-keyconnect
    ```

    Then sign in:

    - **pi-agent-dashboard:** open **Settings > Providers**, click **Needs setup** on **KeyConnect**, then **Sign In**.
    - **pi in a terminal:** run `/login keyconnect`. If pi asks for a method, pick **Sign in with an account**.

    Enter your server address and pick **Sign in with the browser**. You get a code and the address
    `https://<domain>/device`. Open it, type the code, check the tool, computer, time and address shown, and click
    **Approve**. pi gets its own key, named "pi on &lt;your computer&gt;", which you can revoke on **API access** like
    any key. Or pick **Paste an API key** and paste a key you created.

    As an alternative, set these environment variables:

    ```bash
    export KEYCONNECT_BASE_URL=https://<domain>/v1
    export KEYCONNECT_API_KEY=sk-...
    ```

    The page also shows a manual block for `~/.pi/agent/models.json`. Use either the package or the manual block, not both.

    !!! note
        If you use the package, remove an older `keyconnect` entry from `models.json`. It clashes with the package's `keyconnect` provider. Start a new conversation after you switch.

=== "Codex"

    Codex uses the base URL and your key. Copy the snippet from the **API access** page. It shows where the Codex setting lives.

    ```bash
    export KEYCONNECT_API_KEY=sk-...
    # Base URL: https://<domain>/v1
    ```

=== "Claude Code"

    Claude Code uses the Anthropic setting. Set the base URL to your server address without `/v1`:

    ```bash
    export ANTHROPIC_BASE_URL=https://<domain>
    export ANTHROPIC_AUTH_TOKEN=$KEYCONNECT_API_KEY
    ```

    Set `KEYCONNECT_API_KEY` to your key first.

=== "OpenAI or Anthropic SDK"

    Point the SDK at the base URL and pass your key. Copy the snippet for OpenAI SDK from the **API access** page.

    ```bash
    export KEYCONNECT_API_KEY=sk-...
    # OpenAI-style base URL: https://<domain>/v1
    ```

The page recommends `openai-responses` for every model, with Claude Code on the Anthropic setting. For a model family that does not pass the conformance check yet, the page shows "use chat completions for <family>".

## Choose a model

Model ids are provider-prefixed, for example `anthropic/claude-sonnet-4-5`. A bare id such as `claude-sonnet-4-5` works when exactly one provider has it.

If the page says "No models yet", no account in your group is shared with you. Connect one in the [desktop app](desktop-app.md#connect-a-subscription-account), or ask your group to share one. Until then every model answers "Invalid model name".

`GET /v1/models` lists the models you can reach with your key. The list follows your group's accounts and new releases within the hour.

```bash
curl https://<domain>/v1/models -H "Authorization: Bearer sk-..."
```

## Claude usage in your tool

When a Claude subscription account answers, KeyConnect passes Anthropic's usage headers
(`anthropic-ratelimit-unified-*`) back to your tool, streamed or not, in every dialect. pi shows them as the 5-hour
and weekly usage. The numbers describe the account that served the request, your own or one shared in your group,
so they can change when KeyConnect routes the next request to another account. Other providers add no such headers.

## When a request is refused

If every account that KeyConnect tried for your request failed, your tool shows the provider's own error message, with
its `Retry-After` when one is known. It does not show a generic "no room" message. The message never contains a key or
an account email.

A follow-up that only names an earlier answer (`previous_response_id`) is refused when its earlier turns can't be found
and the provider has no Responses API. Send the whole conversation again in that case.

## Revoke an API key

1. Open **API access**.
2. Click **Revoke** next to the key.
3. Confirm "Revoke key <name>? Tools using it stop working immediately." with **Revoke key**. Click **Cancel** to keep it.

The page then shows "<name> no longer works and is deleted." The key stops working everywhere within 60 seconds. Its name can be used again.

## See your signed-in devices

Open the account menu to see the desktop app devices that are signed in. Each row shows the device label and the last use, with **Revoke**.

After you revoke a device, the app on it stops working within 5 minutes and asks you to sign in again.

Signing out of the web workspace does not sign out the desktop app. The app has its own session.

## Related

- [For members](index.md)
- [Desktop app](desktop-app.md)
- [Share and ask for quota](sharing.md)
- [Signing in with a passkey](../passkeys.md)
- [For group admins](../group-admins/index.md)
