// Client of conformance/world.py: the KeyConnect test world (users, keys, accounts, scripted fake provider) of the
// docker test stack, used by the conformance leg.
import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { resolve } from "node:path";
import { createInterface } from "node:readline";

const ROOT = resolve(import.meta.dirname, "../../../..");

export type World = {
  call(op: string, args?: Record<string, unknown>): Promise<any>;
  close(): Promise<void>;
};

export function startWorld(): World {
  const child: ChildProcessWithoutNullStreams = spawn("uv", ["run", "python", "client/pi-provider-tests/conformance/world.py"], { cwd: ROOT, env: process.env });
  const pending: ((line: string) => void)[] = [];
  const stderr: string[] = [];
  child.stderr.on("data", (c) => stderr.push(String(c)));
  createInterface({ input: child.stdout }).on("line", (line) => pending.shift()?.(line));
  child.on("exit", () => { for (const p of pending.splice(0)) p(JSON.stringify({ ok: false, error: `world.py exited: ${stderr.join("").slice(-2000)}` })); });
  const call = (op: string, args: Record<string, unknown> = {}) =>
    new Promise<any>((ok, bad) => {
      pending.push((line) => {
        const out = JSON.parse(line);
        if (out.ok) ok(out); else bad(new Error(`world ${op}: ${out.error}`));
      });
      child.stdin.write(JSON.stringify({ op, ...args }) + "\n");
    });
  return {
    call,
    async close() {
      try { await call("close"); } catch { /* already gone */ }
      child.stdin.end();
      await new Promise<void>((done) => { child.on("exit", () => done()); setTimeout(done, 15_000); });
    },
  };
}
