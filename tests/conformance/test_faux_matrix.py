"""Scripted round-trip matrix (protocol-conformance "Scripted protocol round-trip suite", E5001, X501-X503): pi-ai
faux scripts served by the fake provider in the family's wire format, through KeyConnect, to pi's own client in
every routed dialect (anthropic-messages, openai-responses, openai-completions; Caddy routes no google dialect).
pi must receive what the provider sent, the provider what pi sent, or the documented error.

No real model is called: every deployment's api_base is the fake provider (checked per family and per request).
PR CI runs a slice (`FAST`); `KC_FAUX_FULL=1` (nightly) runs every case. Cases of one family run in one pi-ai
process (`pi_batch.mjs`); failover cases each in their own, after the family's cooldowns are cleared."""

import itertools
import json
import os
import pathlib
import urllib.parse

import httpx
import pytest
from faux_cases import (
    Case,
    applicable,
    assert_case,
    driver_case,
    evaluate,
    full,
    make_scripts,
    run_batch,
    scenarios,
    with_raw,
    xfail,
)
from faux_world import FAKE_HOST, FAMILIES, build
from kcstack import LITELLM

DIALECTS = ("anthropic-messages", "openai-responses", "openai-completions")
FAST = {"text", "three_thinking_tool", "multiturn_2", "redacted_thinking", "unrepresentable"}


def all_cases() -> list[Case]:
    out = []
    for fam, dialect, mode in itertools.product(FAMILIES, DIALECTS, ("stream", "nonstream")):
        for s in scenarios(f"{fam}-{dialect}-{mode}"):
            if applicable(s, fam, dialect, mode):
                out.append(Case(f"{fam}-{dialect}-{mode}-{s.name}", fam, dialect, mode, s))
                if fam == "gemini" and dialect != "anthropic-messages":  # past GEM-1: pi without reasoning
                    out.append(Case(f"{fam}-{dialect}-{mode}-{s.name}-plain", fam, dialect, mode, s, reasoning=False))
    return out


def param(case: Case):
    mark = xfail(case)
    return pytest.param(case, id=case.id, marks=[mark] if mark else [])


CASES = all_cases()
SELECTED = CASES if full() else [c for c in CASES if c.mode == "stream" and c.scenario.name in FAST]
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
    admin = httpx.Client(base_url=LITELLM["a"], headers={"Authorization": f"Bearer {master_key}"}, timeout=30)
    h = Harness(admin, SELECTED)
    yield h
    h.close()
    admin.close()


@pytest.mark.parametrize("case", [param(c) for c in SELECTED])
def test_faux_round_trip(harness, case):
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
            host = urllib.parse.urlsplit(dep["litellm_params"]["api_base"]).netloc
            assert host == FAKE_HOST, (replica, aid, dep["litellm_params"]["api_base"])
