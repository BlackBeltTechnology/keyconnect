"""The family display names the API lists (`catalog/conformance_families.py`) equal the names the release script
writes into the families file (`.github/scripts/conformance_families.py` `NAMES`)."""

import importlib.util
from pathlib import Path

from keyconnect_api.catalog.conformance_families import FAMILIES

SCRIPT = Path(__file__).resolve().parents[2] / ".github/scripts/conformance_families.py"


def test_catalog_names_equal_the_release_script_names():
    spec = importlib.util.spec_from_file_location("conformance_families_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert {k: f.name for k, f in FAMILIES.items()} == mod.NAMES
