"""Scripted round-trip matrix (protocol-conformance "Scripted protocol round-trip suite", E5001, X501-X503): pi-ai
faux scripts served by the fake provider in the family's wire format, through KeyConnect, to pi's own client in
every routed dialect (anthropic-messages, openai-responses, openai-completions; Caddy routes no google dialect).
pi must receive what the provider sent, the provider what pi sent, or the documented error. The same harness runs
seeded random conversations (`faux_gen`, E5002: `KC_FAUX_N`, failing cases kept in `fixtures/faux_regressions.json`)
and LiteLLM's own provider answers at the pinned version (`litellm_cases`, E5003).

No real model is called: every deployment's api_base is the fake provider (checked per family and per request).
The release runs a slice (`FAST`); `KC_FAUX_FULL=1` (local) runs every case. Cases of one family run in one pi-ai
process (`pi_batch.mjs`); failover cases each in their own, after the family's cooldowns are cleared."""

import itertools
import json
import os
import pathlib

import faux_gen
import httpx
import litellm_cases
import pytest
from faux_cases import (
    Case,
    KnownBug,
    Scenario,
    Turn,
    applicable,
    assert_case,
    driver_case,
    evaluate,
    full,
    make_scripts,
    run_batch,
    scenarios,
    wire_for,
    with_raw,
    xfail,
)
from faux_world import FAMILIES, build, check_target
from kcstack import LITELLM

DIALECTS = ("anthropic-messages", "openai-responses", "openai-completions")
FAST = {"text", "three_thinking_tool", "multiturn_2", "redacted_thinking", "unrepresentable"}


def all_cases() -> list[Case]:
    out = []
    for fam, dialect, mode in itertools.product(FAMILIES, DIALECTS, ("stream", "nonstream")):
        for s in scenarios(f"{fam}-{dialect}-{mode}"):
            if applicable(s, fam, dialect, mode):
                out.append(Case(f"{fam}-{dialect}-{mode}-{s.name}", fam, dialect, mode, s))
                if (
                    fam == "gemini" and dialect != "anthropic-messages"
                ):  # pi without reasoning sends `system` (GEM-1 hid these)
                    out.append(Case(f"{fam}-{dialect}-{mode}-{s.name}-plain", fam, dialect, mode, s, reasoning=False))
    return out


def param(case: Case):
    mark = xfail(case)
    return pytest.param(case, id=case.id, marks=[mark] if mark else [])


LITELLM_FAMILY = {"anthropic": "claude", "responses": "openai", "gemini": "gemini"}


def litellm_case_list() -> list[Case]:
    """LiteLLM's provider answers on their family, every dialect; streamed (rendered from the answer, then replayed
    with tool results) and not streamed (the answer sent as-is)."""
    out = []
    for c in litellm_cases.load():
        spec, cid, fam = litellm_cases.spec(c), litellm_cases.case_id(c), LITELLM_FAMILY[c["kind"]]
        n_calls = sum(1 for b in spec["blocks"] if b[0] == "toolCall")
        for dialect in DIALECTS:
            # the answer is sent as-is where the deployment's wire is the answer's own, else rendered from it
            raw = litellm_cases.answer(c) if wire_for(fam, dialect) == c["kind"] else None
            turns = [Turn(spec, then={"toolResults": ["ok ✓"] * n_calls})] if n_calls else [Turn(spec)]
            if n_calls:
                turns.append(Turn({"blocks": [["text", "done ✓"]]}))
            out.append(Case(f"litellm-{cid}-{fam}-{dialect}-stream", fam, dialect, "stream", Scenario(cid, turns)))
            one = Scenario(cid, [Turn(spec)])
            out.append(Case(f"litellm-{cid}-{fam}-{dialect}-nonstream", fam, dialect, "nonstream", one, raw_body=raw))
    return out


CASES = all_cases()
REGRESSIONS = faux_gen.regressions()
GENERATED = [
    c for c in faux_gen.generate(faux_gen.seed(), faux_gen.n_cases()) if c.id not in {r.id for r in REGRESSIONS}
]
LITELLM_CASES = litellm_case_list()
SELECTED = CASES if full() else [c for c in CASES if c.mode == "stream" and c.scenario.name in FAST]
SELECTED_LITELLM = LITELLM_CASES if full() else [c for c in LITELLM_CASES if c.id.endswith("openai-responses-stream")]
assert len(CASES) >= 300, len(CASES)


def dump(case_id: str, problems: list[str], result: dict) -> None:
    """KC_FAUX_DUMP=<dir>: write a failing case's full record (pi messages, upstream and client traffic)."""
    if problems and (d := os.environ.get("KC_FAUX_DUMP")):
        pathlib.Path(d).mkdir(parents=True, exist_ok=True)
        (pathlib.Path(d) / f"{case_id}.json").write_text(json.dumps({"problems": problems, **result}, indent=1))


class Harness:
    """Family worlds (built on first use) and batch results (run on first use, for every selected case)."""

    def __init__(self, admin: httpx.Client, selected: list[Case]):
        self.admin = admin
        self.selected = selected
        self.families: dict = {}
        self.results: dict[str, tuple[dict, list[dict], dict]] = {}

    def family(self, name: str):
        if name not in self.families:
            self.families[name] = build(self.admin, name)
        return self.families[name]

    def result(self, case: Case) -> tuple[dict, list[dict], dict]:
        if case.id not in self.results:
            self._run([c for c in self.selected if c.family == case.family and c.id not in self.results] or [case])
        return self.results[case.id]

    def _cool_off(self, fam) -> None:
        fam.world.r.delete(*[f"kc:cool:{a}" for a in fam.accounts])

    def _run(self, cases: list[Case]) -> None:
        fam = self.family(cases[0].family)
        scripts = make_scripts([t.spec for c in cases for t in c.scenario.turns])
        per_case, at = {}, 0
        for c in cases:
            n = len(c.scenario.turns)
            got = scripts[at : at + n]
            at += n
            if c.scenario.raw:
                got[-1] = with_raw(got[-1])
            per_case[c.id] = got
        drivers = {c.id: driver_case(c, per_case[c.id], fam) for c in cases}
        plain = [c for c in cases if not any(t.fault in ("429", "529") for t in c.scenario.turns)]
        batches = [plain] + [[c] for c in cases if c not in plain]
        for batch in batches:
            if not batch:
                continue
            self._cool_off(fam)
            try:
                out = run_batch([drivers[c.id] for c in batch])
            except Exception as e:  # recorded once per case, never re-run per test
                out = {c.id: {"id": c.id, "turns": [], "crash": repr(e)} for c in batch}
            for c in batch:
                self.results[c.id] = (out.get(c.id) or {"crash": "no output"}, per_case[c.id], drivers[c.id])
        self._cool_off(fam)

    def close(self) -> None:
        for fam in self.families.values():
            fam.world.close()


@pytest.fixture(scope="module")
def harness(master_key):
    # no keep-alive: a family is built after a long pi batch, when LiteLLM has closed an idle pooled connection
    admin = httpx.Client(
        base_url=LITELLM["a"],
        headers={"Authorization": f"Bearer {master_key}"},
        timeout=30,
        limits=httpx.Limits(max_keepalive_connections=0),
    )
    h = Harness(admin, SELECTED + GENERATED + REGRESSIONS + SELECTED_LITELLM)
    yield h
    h.close()
    admin.close()


@pytest.mark.parametrize("case", [param(c) for c in SELECTED])
def test_faux_round_trip(harness, case):
    result, scripts, driver = harness.result(case)
    problems = evaluate(case, scripts, result, driver)
    dump(case.id, problems, result)
    assert_case(case, problems)


@pytest.mark.parametrize("case", [param(c) for c in GENERATED + REGRESSIONS])
def test_faux_generated(harness, case):
    result, scripts, driver = harness.result(case)
    problems = evaluate(case, scripts, result, driver)
    dump(case.id, problems, result)
    try:
        assert_case(case, problems)
    except KnownBug:
        raise
    except AssertionError:
        if case in GENERATED:
            faux_gen.save_failure(case)  # replayed on every later run (fixtures/faux_regressions.json)
        raise


@pytest.mark.parametrize("case", [param(c) for c in SELECTED_LITELLM])
def test_litellm_provider_case(harness, case):
    result, scripts, driver = harness.result(case)
    problems = evaluate(case, scripts, result, driver)
    dump(case.id, problems, result)
    assert_case(case, problems)


@pytest.mark.parametrize("name", list(FAMILIES))
def test_every_deployment_targets_only_the_fake(harness, name):
    # user rule: no real model calls. Every suite deployment on every replica points at the fake provider
    fam = harness.family(name)
    for replica in LITELLM.values():
        for aid in fam.accounts:
            r = httpx.get(
                f"{replica}/model/info",
                headers=dict(harness.admin.headers),
                params={"litellm_model_id": f"dep-{aid}"},
                timeout=10,
            )
            r.raise_for_status()
            (dep,) = r.json()["data"]
            check_target(dep["litellm_params"], f"{replica} dep-{aid}: ")
