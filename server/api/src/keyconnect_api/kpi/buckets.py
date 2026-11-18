"""KPI time ranges and buckets (usage-kpis "Time ranges and buckets").

A range ends now and starts `range` seconds earlier; its buckets are UTC-aligned (epoch multiples of the
bucket size), half-open [start, start + size), and a request is placed by its start time. The first bucket is
partial when the range does not start on a bucket edge, the last when it does not end on one.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

RANGES: dict[str, tuple[int, int]] = {  # range -> (length s, bucket s)
    "1h": (3600, 60),
    "24h": (86400, 900),
    "7d": (7 * 86400, 3600),
    "30d": (30 * 86400, 86400),
}
SUPPORTED = "1h, 24h, 7d, 30d"


@dataclass(frozen=True)
class Window:
    range: str
    start: float  # epoch s, inclusive
    end: float  # epoch s, exclusive
    bucket_s: int
    first: float  # start of the first bucket (<= start)
    n: int  # number of buckets

    @property
    def length_s(self) -> int:
        return RANGES[self.range][0]

    def bucket_start(self, i: int) -> float:
        return self.first + i * self.bucket_s

    def partial(self, i: int) -> bool:
        b = self.bucket_start(i)
        return b < self.start or b + self.bucket_s > self.end

    def index(self, ts: float) -> int:
        return int((ts - self.first) // self.bucket_s)


def window(range_: str, now: float) -> Window:
    """Raises ValueError for an unsupported range (exact match: "24H", "2h", "7d;x" are refused)."""
    if range_ not in RANGES:
        raise ValueError(f"Unsupported range, use one of {SUPPORTED}")
    length, size = RANGES[range_]
    start = now - length
    first = (start // size) * size
    n = int(-(-(now - first) // size))  # ceil
    return Window(range_, start, now, size, first, n)


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat().replace("+00:00", "Z")
