"""WP-gateway L1: attribution reconciled to provider totals (quota "Attribution reconciled to provider totals").

The reconcile rule lives in `kpi.ledger.split` (WP-kpi, read side); this checks it against the group-7 scenarios.
"""

import pytest
from keyconnect_api.kpi.ledger import split


def test_e245_estimates_above_a_zero_total_scale_to_zero():
    """7.17 (#E245): window ends at 0% with estimates 2% -> all scaled to 0, outside 0%."""
    got = split(0.0, 1.0, 0.5, 0.5)
    assert got == {"owner_pct": 0.0, "gifts_pct": 0.0, "group_pct": 0.0, "outside_pct": 0.0}


def test_e245_no_estimates_all_outside():
    """7.17 (#E245): window ends at 30% with estimates 0% -> outside KeyConnect 30%."""
    assert split(30.0, 0.0, 0.0, 0.0)["outside_pct"] == 30.0


def test_spec_scenarios_outside_and_scaled():
    assert split(72.0, 65.0, 0.0, 0.0)["outside_pct"] == pytest.approx(7.0)
    got = split(60.0, 45.0, 15.0, 15.0)  # 75% estimated, a 15% share
    assert got["gifts_pct"] == pytest.approx(12.0) and got["outside_pct"] == 0.0
