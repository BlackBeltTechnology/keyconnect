# docs/research

Source distillations behind the design. Facts cite file:line in the upstream source.

| File | Purpose |
|---|---|
| `9router.md` | 9router audit: features we want, silent drops and fake signatures we avoid. |
| `litellm-1-112.md` | `orjson` -> `meteorjson` in the gateway (fork ends 2027-05-31, open advisories, licences) and why LiteLLM 1.112 waits. |
| `litellm-extension-points.md` | Verified LiteLLM v1.109.1 extension points KeyConnect builds on (hooks, routing strategy, affinity, model management, Anthropic OAuth tokens, model map URL, Responses signature bridge) and what is not used. See change: build-keyconnect-gateway. |
| `litellm-subscriptions.md` | LiteLLM vs subscription providers: what it lacks for Claude Pro/Max, quota windows, sharing. |
| `litellm.md` | LiteLLM distillation: licence and paywalled features, architecture, protocol translation, keys, observability, admin UI, sticky routing. |
| `pi-ai.md` | pi-ai wire protocol distillation (dialects, signatures, custom providers). |
| `spikes/s2-litellm-admin-crosscheck/` | LiteLLM 1.109.1 admin pages vs KeyConnect code and specs (4 parallel audits): Chat/Moyai not removable, Moyai mints keys, access groups widen models, router settings DB-writable, budget/user reconcile gaps. See change: group-admins-and-admin-plugin. |
| `similar.md` | Comparable projects. |
