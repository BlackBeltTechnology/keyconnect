// Module resolution hook: a package under ../pi-provider has no node_modules, so a bare import of a pi host package
// from its sources resolves from this tests package instead (pi's own extension loader maps host packages the same way).
import { registerHooks } from "node:module";

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith("@earendil-works/") && context.parentURL?.includes("/client/pi-provider/")) {
      return nextResolve(specifier, { ...context, parentURL: new URL("../../package.json", import.meta.url).href });
    }
    return nextResolve(specifier, context);
  },
});
