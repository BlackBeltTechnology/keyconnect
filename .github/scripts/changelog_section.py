"""The CHANGELOG section of a version as release text (release-notes.sh), without its heading.

A version without a section (dry run, pre-release) uses `## Unreleased`. Wrapped lines are joined: GitHub shows every
line break of a release text. Usage: changelog_section.py X.Y.Z [--file CHANGELOG.md]
"""

import argparse
import re
from pathlib import Path


def section(text: str, name: str) -> str:
    m = re.search(rf"(?ms)^## {re.escape(name)}(?: [^\n]*)?\n(.*?)(?=^## |\Z)", text)
    return m.group(1).strip() if m else ""


def joined(text: str) -> str:
    return re.sub(r"\n {2,}(?!- )(?=\S)", " ", text)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("version")
    p.add_argument("--file", type=Path, default=Path(__file__).resolve().parents[2] / "CHANGELOG.md")
    a = p.parse_args()
    log = a.file.read_text(encoding="utf-8")
    print(joined(section(log, a.version) or section(log, "Unreleased") or "No changes listed."))
