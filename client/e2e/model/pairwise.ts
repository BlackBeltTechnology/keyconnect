// Constrained pairwise (2-way) covering array, AETG-style greedy (Cohen et al. 1997; NIST SP 800-142): every
// feasible pair of factor levels appears in at least one row. Deterministic: a seeded PRNG, so a row number names
// the same world on every run and in CI.

export type Factors = Record<string, readonly string[]>;
export type Row<F extends Factors> = { [K in keyof F]: F[K][number] };
/** A pair that no valid row may hold: [factor, level, factor, level]. */
export type Forbidden = readonly [string, string, string, string];

export function rng(seed: number) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const key = (f1: string, l1: string, f2: string, l2: string) => (f1 < f2 ? `${f1}=${l1}|${f2}=${l2}` : `${f2}=${l2}|${f1}=${l1}`);

export function forbids(forbidden: readonly Forbidden[]) {
  const bad = new Set(forbidden.map(([a, x, b, y]) => key(a, x, b, y)));
  return (f1: string, l1: string, f2: string, l2: string) => bad.has(key(f1, l1, f2, l2));
}

/** All feasible pairs (not forbidden themselves). Constraints here are pairwise only, so a pair is feasible iff it
 * is not forbidden and a full row exists around it; `pairwise` asserts the latter while building. */
export function pairs(factors: Factors, forbidden: readonly Forbidden[]): Set<string> {
  const bad = forbids(forbidden);
  const names = Object.keys(factors);
  const out = new Set<string>();
  for (let i = 0; i < names.length; i++)
    for (let j = i + 1; j < names.length; j++)
      for (const x of factors[names[i]]) for (const y of factors[names[j]]) if (!bad(names[i], x, names[j], y)) out.add(key(names[i], x, names[j], y));
  return out;
}

export function covered(rows: Record<string, string>[]): Set<string> {
  const out = new Set<string>();
  for (const r of rows) {
    const names = Object.keys(r);
    for (let i = 0; i < names.length; i++) for (let j = i + 1; j < names.length; j++) out.add(key(names[i], r[names[i]], names[j], r[names[j]]));
  }
  return out;
}

export function pairwise<F extends Factors>(factors: F, forbidden: readonly Forbidden[] = [], seed = 1, candidates = 40): Row<F>[] {
  const rand = rng(seed);
  const bad = forbids(forbidden);
  const names = Object.keys(factors);
  const todo = pairs(factors, forbidden);
  const rows: Row<F>[] = [];
  const ok = (r: Record<string, string>, f: string, l: string) => Object.entries(r).every(([g, m]) => !bad(f, l, g, m));
  while (todo.size) {
    let best: Record<string, string> | null = null; let bestGain = -1;
    for (let c = 0; c < candidates; c++) {
      // Seed the candidate with one uncovered pair, then fill the other factors greedily in a random order.
      const seedPair = [...todo][Math.floor(rand() * todo.size)].split("|").map((p) => p.split("="));
      const r: Record<string, string> = Object.fromEntries(seedPair);
      const order = names.filter((n) => !(n in r)).sort(() => rand() - 0.5);
      for (const f of order) {
        let pick: string | null = null; let gain = -1;
        for (const l of [...factors[f]].sort(() => rand() - 0.5)) {
          if (!ok(r, f, l)) continue;
          const g = Object.entries(r).filter(([h, m]) => todo.has(key(f, l, h, m))).length;
          if (g > gain) { gain = g; pick = l; }
        }
        if (pick === null) break;
        r[f] = pick;
      }
      if (Object.keys(r).length !== names.length) continue;
      const g = [...covered([r])].filter((p) => todo.has(p)).length;
      if (g > bestGain) { bestGain = g; best = r; }
    }
    if (!best || bestGain <= 0) throw new Error(`pairwise: ${todo.size} pairs cannot be placed in a valid row, e.g. ${[...todo][0]}`);
    for (const p of covered([best])) todo.delete(p);
    rows.push(Object.fromEntries(names.map((n) => [n, best![n]])) as Row<F>);
  }
  return rows;
}
