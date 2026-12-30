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

/** `jobs admin-password`: the temporary password it prints; throws with its message when it refuses. */
export function adminPassword(...args: string[]): string {
  const out = execFileSync(
    `${ROOT}/ops/test-stack.sh`,
    [SLOT, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-m", "keyconnect_api.jobs", "admin-password", ...args],
    { cwd: ROOT, encoding: "utf8", stdio: "pipe" },
  );
  return /temporary password: (\S+)/.exec(out)![1];
}

/** The person's record (as a first sign-in creates it: name, verified email), placed in `group` as home group. */
export function place(userId: string, group?: string, name?: string, email?: string): void {
  membership("user", userId, ...(name ? ["--name", name] : []), ...(email ? ["--email", email] : []));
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

/** The person leaves their home group (an earlier run's record of a re-created account); no record: nothing. */
export function forget(userId: string): void {
  try {
    membership("home", userId, "-");
  } catch {
    // never signed in / no record
  }
}
