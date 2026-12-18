// Admin-host front door (design D14, admin-plugin "Admin site opens in KeyConnect the first time"): the first visit opens
// LiteLLM in the KeyConnect workspace; afterwards LiteLLM's own remembered choice wins. LiteLLM keeps the workspace in
// localStorage["litellm_plugin_mode"] (1.109.1, conformance-checked). Served at /kc-plugin/start (same origin as /ui).
try {
  if (localStorage.getItem("litellm_plugin_mode") === null) localStorage.setItem("litellm_plugin_mode", "keyconnect");
} catch (e) { /* storage blocked: LiteLLM opens AI Gateway, the switcher still works */ }
location.replace("/ui/");
