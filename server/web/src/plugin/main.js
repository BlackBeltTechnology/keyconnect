// Plugin entry (separate Vite entry, served by keyconnect-api at /kc-plugin/ on the LiteLLM admin host, design D7).
import { setSprite } from "../components/ui.js";

setSprite("/kc-plugin/vendor/icons.svg");
await import("./app.js");
