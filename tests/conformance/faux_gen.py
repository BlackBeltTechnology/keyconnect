"""Seeded random faux conversations for the round-trip suite (E5002): property-based cases through the same harness
and invariants as the matrix (`test_faux_matrix.py`).

`KC_FAUX_N` cases per run (release 8; 200 for a full local run), from `KC_FAUX_SEED` (default: a fresh seed per
run, shown in every case id). A failing case is written whole (scenario, family, dialect, mode) to
`fixtures/faux_regressions.json` and replayed on every later run, so a fix is checked against it even after the
generator changes."""

import dataclasses
import json
import os
import pathlib
import random
import time

from faux_cases import UNICODE_ARGS, Case, Scenario, Turn, sig, wire_for
from faux_world import FAMILIES

HERE = pathlib.Path(__file__).parent
REGRESSIONS = HERE / "fixtures/faux_regressions.json"
DIALECTS = ("anthropic-messages", "openai-responses", "openai-completions")
TEXTS = ["Hello.", "Zwei Wörter ✓", "漢字とかな", "emoji 🦀👩‍💻", 'quote " and \\ back', "line\nbreak", "a\u2028b"]
THOUGHTS = ["Let me think.", "Step two: compare.", "naïve ✓", "", "x" * 9000]


def n_cases() -> int:
    return int(os.environ.get("KC_FAUX_N", "8"))


def seed() -> int:
    return int(os.environ.get("KC_FAUX_SEED") or time.time_ns() % 1_000_000_007)


def _args(rng: random.Random, depth: int = 0) -> dict:
    out: dict = {}
    for k in range(rng.randint(0, 4)):
        roll = rng.random()
        if roll < 0.3:
            out[f"s{k}"] = rng.choice(TEXTS)
        elif roll < 0.5:
            out[f"n{k}"] = rng.choice([0, -1, 2.5, 10**12, None, True, False])
        elif roll < 0.7 and depth < 2:
            out[f"o{k}"] = _args(rng, depth + 1)
        elif roll < 0.85:
            out[f"l{k}"] = [rng.choice(TEXTS), rng.randint(0, 9), {}]
        else:
            out[f"u{k}"] = UNICODE_ARGS
    return out


def scenario(rng: random.Random, tag: str, wire: str) -> tuple[Scenario, str]:
    """A random valid conversation for `wire`, and its mode."""
    n_turns = rng.choice([1, 1, 2, 2, 3, 4])
    turns: list[Turn] = []
    signed = calls = 0
    for k in range(n_turns):
        last = k == n_turns - 1
        blocks: list[list] = []
        if wire in ("anthropic", "responses") and rng.random() < 0.15:
            blocks.append(["thinking", "", {"signature": sig(tag, 100 + signed), "redacted": True}])
            signed += 1
        for _ in range(rng.choice([0, 0, 1, 1, 2, 3])):
            blocks.append(["thinking", rng.choice(THOUGHTS), {"signature": sig(tag, signed)}])
            signed += 1
        for _ in range(rng.choice([0, 1, 1, 2])):
            blocks.append(["text", rng.choice(TEXTS)])
        n_calls = 0 if last and rng.random() < 0.7 else rng.choice([0, 1, 1, 2, 3])
        for _ in range(n_calls):
            blocks.append(["toolCall", rng.choice(["lookup", "fetch", "store"]), _args(rng), f"call_{calls}"])
            calls += 1
        if not any(b[0] in ("text", "toolCall") for b in blocks):
            # thinking alone is empty output on a wire without reasoning (spike 2.14 guard: a loud error)
            blocks.append(["text", rng.choice(TEXTS)])
        then = None
        if not last:
            then = {"toolResults": [rng.choice(TEXTS) for _ in range(n_calls)]} if n_calls else {"user": "Go on ✓"}
        turns.append(Turn({"blocks": blocks}, then=then))
    expect, raw = "ok", False
    roll = rng.random()
    if n_turns == 1 and roll < 0.08:
        turns[0].fault = rng.choice(["cut", "error"])
        if turns[0].fault == "cut":  # the cut lands inside the last block: make it a long one
            turns[0].spec["blocks"].append(["text", "cut here " * 1500])
        expect = "error"
    elif roll < 0.14:
        turns[0].fault = rng.choice(["429", "529"])
    elif roll < 0.2 and wire in ("anthropic", "responses", "gemini"):
        expect, raw = "unrepresentable", True
    name = f"gen-{tag}"
    mode = "nonstream" if n_turns == 1 and expect != "error" and not turns[0].fault and rng.random() < 0.2 else "stream"
    needs = (
        {"anthropic", "responses"}
        if any(b[2:] and b[2].get("redacted") for t in turns for b in t.spec["blocks"])
        else set()
    )
    return Scenario(name, turns, expect=expect, needs=needs, raw=raw), mode


def generate(base: int, n: int) -> list[Case]:
    out = []
    for i in range(n):
        rng = random.Random(f"{base}/{i}")
        family, dialect = rng.choice(list(FAMILIES)), rng.choice(DIALECTS)
        tag = f"s{base}-{i}"
        s, mode = scenario(rng, tag, wire_for(family, dialect))
        out.append(Case(f"gen-{tag}-{family}-{dialect}-{mode}", family, dialect, mode, s))
    return out


def to_json(case: Case) -> dict:
    d = dataclasses.asdict(case)
    d["scenario"]["needs"] = sorted(d["scenario"]["needs"])
    return d


def from_json(d: dict) -> Case:
    s = d["scenario"]
    scen = Scenario(s["name"], [Turn(**t) for t in s["turns"]], s["expect"], set(s["needs"]), s["raw"])
    return Case(d["id"], d["family"], d["dialect"], d["mode"], scen, d.get("reasoning", True))


def regressions() -> list[Case]:
    if not REGRESSIONS.exists():
        return []
    return [from_json(d) for d in json.loads(REGRESSIONS.read_text())["cases"]]


def save_failure(case: Case) -> None:
    """Keeps a failing generated case (replayed on every later run until removed with its fix)."""
    data = json.loads(REGRESSIONS.read_text()) if REGRESSIONS.exists() else {"cases": []}
    if any(d["id"] == case.id for d in data["cases"]):
        return
    data["cases"].append(to_json(case))
    REGRESSIONS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
