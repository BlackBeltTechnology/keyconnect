# Spike S2: LiteLLM admin pages vs what KeyConnect owns (cross-check)

Change `group-admins-and-admin-plugin`. Four independent read-only audits, run in parallel on 2026-12-15 against the
production pin LiteLLM 1.109.1 (`.venv` source and its built admin UI) and KeyConnect's code and specs.

| File | Source of truth | Covers |
|---|---|---|
| `litellm-pages-a.md` | LiteLLM source + UI bundle | AI Gateway and Developer Tools pages: endpoints read/written, objects, licence gates, config to hide |
| `litellm-pages-b.md` | LiteLLM source + UI bundle | Observability, Access Control, Settings, the workspace switcher (Chat, Moyai) |
| `keyconnect-from-code.md` | KeyConnect code | Everything KeyConnect writes, reconciles, guards or blocks in LiteLLM, mapped to admin pages |
| `keyconnect-from-specs.md` | openspec specs + docs only | The same, as required by the specs; contradictions and gaps (X1-X21) |

## Results that change the design

- **Chat and Moyai cannot be removed by configuration.** The switcher draws both unconditionally. `enable_chat_ui`
  (default true) only greys Chat out and redirects `/ui/chat/*`; Moyai has no setting. Only `DISABLE_ADMIN_UI` (whole
  UI) or a forked UI build removes them. Neutralise: pin `enable_chat_ui: false` in `config.yaml`; 404 `/ui/moyai*`
  and `/moyai/*` on the admin host.
- **Moyai mints virtual keys** through `POST /moyai/connect/exchange`, a public route checked by an HMAC over the
  master key (`moyai_endpoints.py`). Reconcile blocks such a key as foreign; the edge should refuse the route.
- **Access groups widen model access** of keys and teams past a team restriction (`auth_checks.py`). Not in any spec,
  not reconciled.
- **Router settings are DB-writable** from Router Settings and Cost Optimization (`POST /config/update`); only keys
  pinned in `config.yaml` are refused (`reject_config_owned_writes`).
- **Code gaps vs spec:** extra LiteLLM users are only logged; key/team budget, tpm, models and expiry are not
  reconciled; UI settings live in LiteLLM's DB although settings change through git.

The decision aid is `mockups/admin-surfaces/scope.html`.
