"""The repository carries no deployment names, personal data or machine paths: examples use fixture domains
(example.com, northwind.dev, .test) and generic hosts (`<domain>`)."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = [
    (re.compile(r"cluster1", re.I), "a real deployment name"),
    (re.compile(r"judo\.technology", re.I), "a real deployment host"),
    (re.compile(r"[A-Za-z0-9._%+-]+@blackbelt\.hu", re.I), "a real person's email"),
    (re.compile(r"/Users/[a-z][a-z0-9_-]*/|/home/(?!ana/|runner/|user/|pi/)[a-z][a-z0-9_-]*/"), "a local machine path"),
    (re.compile(r"/tmp/kc-spike"), "a local scratch path"),
]
SKIP = re.compile(r"(^|/)(node_modules|\.venv)/|\.lock$|package-lock\.json$|\.png$|\.ico$|\.icns$|\.woff2?$")


def test_no_private_data_in_tracked_files():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    hits = []
    for f in files:
        if SKIP.search(f) or f == "tests/release/test_no_private_data.py":
            continue
        try:
            text = (ROOT / f).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for pat, why in FORBIDDEN:
                if pat.search(line):
                    hits.append(f"{f}:{n}: {why}: {line.strip()[:100]}")
    assert not hits, "\n".join(hits)
