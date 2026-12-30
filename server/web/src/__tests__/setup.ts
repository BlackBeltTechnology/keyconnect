// jsdom gaps: matchMedia (theme), and what the charts (Recharts) need.
import { vi } from "vitest";

const media = new Map<string, boolean>();
export const setMedia = (query: string, matches: boolean) => media.set(query, matches);
vi.stubGlobal("matchMedia", (query: string) => ({
  get matches() { return media.get(query) ?? false; },
  media: query, addEventListener: () => {}, removeEventListener: () => {},
}));
vi.stubGlobal("requestAnimationFrame", () => 0);
vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} }); // the Usage chart (Recharts)
