// KeyConnect provider for pi. One provider configuration, no network I/O at load.
// See ../README.md and openspec change add-pi-provider-package.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { login } from "./login.ts";
import { fetchModels, offlineModels } from "./models.ts";
import { createStreamSimple } from "./stream.ts";

export default function keyconnect(pi: ExtensionAPI): void {
  // The environment way only when a variable is set: an `apiKey` also gives pi (and the pi-agent-dashboard) a generic
  // "API key" sign-in that stores a key without the server address.
  const fromEnv = process.env.KEYCONNECT_API_KEY || process.env.KEYCONNECT_BASE_URL;
  pi.registerProvider("keyconnect", {
    name: "KeyConnect",
    api: "keyconnect",
    ...(fromEnv ? { apiKey: "$KEYCONNECT_API_KEY" } : {}),
    streamSimple: createStreamSimple() as any,
    async refreshModels(ctx) {
      if (!ctx.allowNetwork) return offlineModels(ctx as any) as any;
      return (await fetchModels(ctx as any)) as any;
    },
    oauth: {
      name: "KeyConnect",
      login: login as any,
      // The credential never expires, so pi never calls this.
      refreshToken: async (credential: any) => credential,
      // `<server>|<key>`: streamSimple splits it, so the key goes only to the server stored with it.
      getApiKey: (credential: any) => `${credential.server}|${credential.access}`,
    },
  } as any);
}
