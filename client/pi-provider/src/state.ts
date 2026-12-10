// Process-wide state outside the module, so a reload of the extension (new module instance, same process: the
// a package reload) still sees the last list and the dialect map (design D3, D2).
import type { Dialect, KeyConnectModel } from "./models.ts";

export type State = {
  /** last mapped list and the server it came from */
  list?: { server: string; models: KeyConnectModel[] };
  /** `${server}\n${model id}` -> recommended API */
  dialects: Map<string, Dialect>;
};

const KEY = Symbol.for("keyconnect.pi-provider");

export function state(): State {
  const g = globalThis as unknown as Record<symbol, State | undefined>;
  return (g[KEY] ??= { dialects: new Map() });
}
