"""Release gate over per-family live conformance results (protocol-conformance "Listed families gated on chat
completions"): a family listed as "use chat completions for <family>" is gated on its chat completions run, every
other family on its `openai-responses` run.

`blockers(results, listed)`: results = {family: {"responses": "pass"|"fail", "chat": "pass"|"fail"}}; returns the
blocking reasons (empty = not blocked). CLI: `python release_gate.py results.json listed.json` exits 1 when blocked.
"""

import json
import sys


def blockers(results: dict[str, dict[str, str]], listed: set[str]) -> list[str]:
    out = []
    for family, runs in sorted(results.items()):
        run = "chat" if family in listed else "responses"
        if runs.get(run) != "pass":
            out.append(f"{family}: {run} run {runs.get(run, 'missing')}")
    return out


if __name__ == "__main__":
    got = blockers(json.loads(open(sys.argv[1]).read()), set(json.loads(open(sys.argv[2]).read())))
    print("\n".join(got) or "not blocked")
    sys.exit(1 if got else 0)
