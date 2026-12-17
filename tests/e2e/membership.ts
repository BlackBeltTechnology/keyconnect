// KeyConnect's membership records from the L3 suites (keyconnect-owns-membership): `jobs membership <op>` in the
// slot's keyconnect-api container (the membership service, source "cli"). Keycloak only holds accounts.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = fileURLToPath(new URL("../..", import.meta.url));
const SLOT = (process.env.COMPOSE_PROJECT_NAME ?? "keyconnect-s0").split("-s").pop() ?? "0";

export function membership(...args: string[]): Record<string, unknown> {
  const out = execFileSync(
    `${ROOT}/ops/test-stack.sh`,
    [SLOT, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-m", "keyconnect_api.jobs", "membership", ...args],
    { cwd: ROOT, encoding: "utf8" },
  );
  return JSON.parse(out.trim().split("\n").pop() ?? "{}");
}

/** The person's record (as a first sign-in creates it), placed in `group` as home group when given. */
export function place(userId: string, group?: string): void {
  membership("user", userId);
  if (group) membership("home", userId, membership("group-ensure", group).group as string);
}

/** Test reset: no KeyConnect admin at all (the lockout guard forbids it through the service). */
export function clearAdmins(): void {
  execFileSync(
    `${ROOT}/ops/test-stack.sh`,
    [SLOT, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "keyconnect", "-c", "delete from roles where role = 'keyconnect-admin'"],
    { cwd: ROOT, encoding: "utf8" },
  );
}
