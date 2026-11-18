"""Time ranges and buckets (tasks 9.10, 9.11, 9.35; spec scenarios for 1h and 7d)."""

from datetime import UTC, datetime

import pytest
from keyconnect_api.kpi.buckets import iso, window


def at(h: int, m: int = 0, s: float = 0, day: int = 10) -> float:
    return datetime(2027, 3, day, h, m, tzinfo=UTC).timestamp() + s


def partials(w) -> list[int]:
    return [i for i in range(w.n) if w.partial(i)]


def test_24h_buckets_at_14_20_and_14_15():
    w = window("24h", at(14, 20))
    assert (w.n, w.bucket_s, iso(w.first)) == (97, 900, "2027-03-09T14:15:00Z")
    assert partials(w) == [0, 96]
    w = window("24h", at(14, 15))
    assert (w.n, partials(w), iso(w.first)) == (96, [], "2027-03-09T14:15:00Z")


def test_30d_buckets_are_utc_days():
    w = window("30d", at(14, 20))
    assert (w.n, partials(w)) == (31, [0, 30])
    w = window("30d", at(0, 0))
    assert (w.n, partials(w)) == (30, [])
    assert all(iso(w.bucket_start(i)).endswith("T00:00:00Z") for i in range(w.n))


def test_7d_and_1h():
    w = window("7d", at(14, 20))
    assert (w.n, iso(w.first), partials(w)) == (169, "2027-03-03T14:00:00Z", [0, 168])
    w = window("1h", at(9, 0))
    assert (w.n, iso(w.first), partials(w)) == (60, "2027-03-10T08:00:00Z", [])


def test_request_placed_by_start_time_half_open():
    w = window("1h", at(9, 30))
    b0859 = w.index(at(8, 59))
    assert w.index(at(8, 59, 50)) == b0859  # ends 09:00:20, still the 08:59 bucket
    assert w.index(at(8, 59, 59.999)) == b0859
    assert w.index(at(9, 0)) == b0859 + 1
    assert iso(w.bucket_start(b0859 + 1)) == "2027-03-10T09:00:00Z"


@pytest.mark.parametrize("bad", ["2h", "24H", "-1h", "7d;drop", "90d", ""])
def test_unsupported_ranges(bad):
    with pytest.raises(ValueError, match="1h, 24h, 7d, 30d"):
        window(bad, at(9))
