"""The conformance family catalog (`catalog/conformance_families.py`) matches what the family runs deploy
(`test_families.py`): each key's serving prefixes are the model prefixes of the provider definitions whose account
`family` the run's account uses, and display names are unique."""

import json
from pathlib import Path

from keyconnect_api.catalog.conformance_families import FAMILIES as CATALOG
from test_families import FAMILIES as RUNS

PROVIDERS = Path(__file__).resolve().parents[2] / "server/api/src/keyconnect_api/accounts/providers"
# the account `family` each run in test_families.py deploys (`kc.account(..., family=...)`)
RUN_ACCOUNT_FAMILY = {
    "claude": "anthropic",
    "openai": "openai",
    "gemini": "google",
    "deepseek": "deepseek",
    "kimi": "moonshot",
    "glm": "zai",
}


def test_every_run_has_a_catalog_entry_and_back():
    assert set(CATALOG) == set(RUNS) == set(RUN_ACCOUNT_FAMILY)


def test_providers_match_the_family_run_deployments():
    defs = [json.loads(p.read_text()) for p in sorted(PROVIDERS.glob("*.json"))]
    for key, fam in CATALOG.items():
        prefixes = {d["deployment"]["modelPrefix"] for d in defs if d["family"] == RUN_ACCOUNT_FAMILY[key]}
        assert prefixes == set(fam.prefixes), key


def test_display_names_are_unique():
    names = [f.name for f in CATALOG.values()]
    assert len(set(names)) == len(names)
