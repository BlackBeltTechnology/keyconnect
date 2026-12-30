// Keycloak admin REST and login helpers shared by the theme L3 specs (theme.spec.ts, keycloak-pages.spec.ts).
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";

export const KC = process.env.KC_KEYCLOAK_ADMIN_URL ?? "http://127.0.0.1:18081/auth";
export const PASSWORD = "theme-e2e-password";
export type Api = (method: string, path: string, body?: unknown) => Promise<Response>;

export function env(name: string): string {
  const line = readFileSync(new URL("../../ops/.env", import.meta.url), "utf8").split("\n").find((l) => l.startsWith(`${name}=`));
  if (!line) throw new Error(`${name} missing in ops/.env`);
  return line.slice(name.length + 1);
}

export async function admin(): Promise<Api> {
  const res = await fetch(`${KC}/realms/master/protocol/openid-connect/token`, {
    method: "POST",
    body: new URLSearchParams({ grant_type: "password", client_id: "admin-cli", username: "bootstrap-admin", password: env("KC_BOOTSTRAP_ADMIN_PASSWORD") }),
  });
  if (!res.ok) throw new Error(`keycloak admin token: ${res.status}`);
  const { access_token } = await res.json();
  return (method, path, body) =>
    fetch(`${KC}/admin/realms${path}`, { method, headers: { Authorization: `Bearer ${access_token}`, "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
}

export async function ensureRealm(api: Api, realm: string, idps: { alias: string; providerId: string; enabled: boolean }[] = []) {
  const res = await api("POST", "", { realm, enabled: true, loginTheme: "keyconnect", rememberMe: true, resetPasswordAllowed: true });
  if (![201, 409].includes(res.status)) throw new Error(`create realm ${realm}: ${res.status}`);
  for (const idp of idps) {
    const body = { ...idp, config: { clientId: "kc-theme-e2e", clientSecret: "not-a-secret" } };
    const r = await api("POST", `/${realm}/identity-provider/instances`, body);
    if (r.status === 409) await api("PUT", `/${realm}/identity-provider/instances/${idp.alias}`, body);
    else if (r.status !== 201) throw new Error(`create idp ${idp.alias}: ${r.status} ${await r.text()}`);
  }
}

export async function recreateUser(api: Api, username: string, extra: Record<string, unknown> = {}, realm = "kc-theme") {
  // the realm makes the email the username
  const found = await (await api("GET", `/${realm}/users?exact=true&username=${encodeURIComponent(username)}`)).json();
  for (const u of found) await api("DELETE", `/${realm}/users/${u.id}`);
  const res = await api("POST", `/${realm}/users`, {
    username, email: username, firstName: "Theme", lastName: "Test", enabled: true, emailVerified: true,
    ...extra, credentials: [{ type: "password", value: PASSWORD, temporary: false }, ...((extra.credentials as unknown[]) ?? [])],
  });
  if (res.status !== 201) throw new Error(`create user ${username}: ${res.status} ${await res.text()}`);
}

export function totp(secret: string, at = Date.now()): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(at / 30000)));
  const h = createHmac("sha1", Buffer.from(secret, "utf8")).update(counter).digest();
  const o = h[h.length - 1] & 0xf;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

// Keycloak's own account console starts the login (PKCE, fixed challenge; the test never redeems the code).
export const loginUrl = (realm: string) =>
  `/auth/realms/${realm}/protocol/openid-connect/auth?` +
  new URLSearchParams({
    client_id: "account-console", response_type: "code", scope: "openid", code_challenge_method: "S256",
    code_challenge: "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM", redirect_uri: `${process.env.KC_BASE_URL ?? "http://localhost:8480"}/auth/realms/${realm}/account/`,
  });
