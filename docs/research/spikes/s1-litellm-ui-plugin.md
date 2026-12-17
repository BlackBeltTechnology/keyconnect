# Spike S1: LiteLLM UI plugins (iframe hosting and identity claim)

## Question

> Change group-admins-and-admin-plugin, design D7: how does the LiteLLM admin UI load a plugin registered in
> `general_settings.plugins`? Does it load the plugin's URL directly in the iframe, or through `/plugin-proxy`, where
> LiteLLM forces `CSP: sandbox` and scripts cannot run? How does the identity claim reach the plugin?

## Verdict

The iframe loads the plugin URL **directly**. The claim arrives by `postMessage`. `plugin_key` and `/plugin-proxy`
are not needed for an iframe plugin. KeyConnect serves the plugin from `https://gateway.<domain>/kc-plugin`, behind
the admin gate (design D7/D8).

## Evidence (pinned LiteLLM v1.109.1, image `ghcr.io/berriai/litellm@sha256:11175975…`)

- **UI bundle**, `litellm/proxy/_experimental/out/_next/static/chunks/2vj12ulas06oa.js` (active-plugin view):
  - `GET /api/plugins/auth-token?plugin_name=<name>` with the user's UI token gives `{session_claim}`;
  - it renders `<iframe src="${url.replace(/\/$/, "")}/" allow="clipboard-write">`;
  - on iframe `load` it calls `contentWindow.postMessage({type: "litellm-auth", session_claim}, url)`.
- **Mode state**, chunk `0s3qnzd8b57y0.js`:
  - `GET /api/plugins` lists the plugins;
  - the selected mode is kept in `localStorage["litellm_plugin_mode"]` (default `ai-gateway`);
  - choosing a plugin replaces the AI Gateway view with the iframe.
- **Admin form**, chunk `37-ssn2960mdx.js`: "Plugin Key: Optional … injected … only when litellm reverse-proxies API
  calls to the plugin's backend (/plugin-proxy/<name>/*). Leave blank for plugins that use the forwarded litellm user
  token (e.g. iframe plugins)." The form also says each plugin must expose `GET /api/plugin-manifest`. This build's UI
  does not read `nav_items`.
- **Claim**, `litellm/proxy/plugin_routes.py`:
  - `_plugin_fernet` (:141): the claim is a Fernet token with key
    `urlsafe_b64encode(HMAC-SHA256(LITELLM_SALT_KEY, plugin_name))`;
  - claim fields are `{plugin, user_id, user_role, exp}`, and `exp` is 30 s;
  - without `LITELLM_SALT_KEY`, the auth-token route answers 503.
- **Admin UI sign-in needs a database.** Without `DATABASE_URL` the login page shows "Not connected to DB!".

## Reproduction

`mockups/admin-surfaces/README.md` ("Inside the real LiteLLM admin site"): a throwaway Postgres, the pinned upstream
image with `mockups/admin-surfaces/litellm/config.yaml`, and `plugin_server.py` on port 4610. In the observed run:

- the iframe loaded `http://localhost:4610/kc-plugin/`;
- the frame received the claim;
- `POST /kc-plugin/api/plugin-auth` decrypted it with the derived key, giving
  `{"plugin": "keyconnect", "user_id": "default_user_id", "user_role": "proxy_admin"}`.

## Consequences

- The plugin URL must be reachable by the browser. Serve it on the LiteLLM admin host so the existing gate guards it,
  and so it is the same origin as the LiteLLM UI. Same origin also lets the plugin follow LiteLLM's theme. Cross-origin
  in the mock, the plugin could not, and a light LiteLLM bar sat over a dark plugin.
- keyconnect-api needs only the derived key (`KC_PLUGIN_AUTH_KEY`), never `LITELLM_SALT_KEY`.
- The claim names a LiteLLM user id. KeyConnect's seat sync creates admins with their Keycloak ids, so the claim must
  match the gate session's user.
- Conformance on each LiteLLM bump: the plugin is listed, and its claim decrypts with the derived key. The L3 test
  opens it from the UI.
