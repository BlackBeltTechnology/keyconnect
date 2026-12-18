// Types for the e2e suite (tests/e2e imports mock.js from TypeScript).
export type MockResponse = { status: number; body: unknown };
export interface Mock {
  handle(method: string, url: string, body?: unknown, headers?: Record<string, string>): MockResponse | Promise<MockResponse>;
  state: { me: Record<string, any>; devices: any[]; access: Record<string, any>; keys: any[]; device: Record<string, any>; deviceAnswers: any[]; calls: string[] };
}
export function createMock(overrides?: Record<string, unknown>): Mock;
export function installFetchMock(overrides?: Record<string, unknown>): Mock;
export const ME: Record<string, any>;
export const DOWNLOADS: { version: string; gpg_fingerprint: string; installers: any[]; [k: string]: any };
export const INSIGHT: Record<string, any>;
