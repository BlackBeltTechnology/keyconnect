"""Live conformance JUnit report -> families on the chat completions fallback (protocol-conformance "One endpoint,
openai-responses for every model": a family failing its `openai-responses` run is listed until a run passes).

`python3 conformance_families.py live.xml out.json`: writes the display names of the families whose
`test_one_openai_responses_entry_answers_every_family[<family>]` failed (the file the keyconnect-api image bakes in,
read by `/api/web/access`); exits 1 when any other test failed or errored (those still block the release).
"""

import json
import re
import sys
import xml.etree.ElementTree as ET

NAMES = {
    "claude": "Claude",
    "openai": "OpenAI",
    "gemini": "Gemini",
    "deepseek": "DeepSeek",
    "kimi": "Kimi",
    "glm": "GLM",
}
FAMILY_RUN = re.compile(r"^test_one_openai_responses_entry_answers_every_family\[(\w+)\]$")


def listed(report: str) -> tuple[list[str], list[str]]:
    """(families failing their responses run, other failed tests)."""
    families, blocking = [], []
    for case in ET.parse(report).iter("testcase"):
        if case.find("failure") is None and case.find("error") is None:
            continue
        name = case.get("name", "")
        m = FAMILY_RUN.match(name)
        if m and m.group(1) in NAMES:
            families.append(NAMES[m.group(1)])
        else:
            blocking.append(f"{case.get('classname', '')}::{name}")
    return sorted(set(families)), blocking


if __name__ == "__main__":
    fams, blocking = listed(sys.argv[1])
    with open(sys.argv[2], "w") as f:
        f.write(json.dumps(fams) + "\n")
    print("chat completions families:", ", ".join(fams) or "none")
    print("\n".join(f"blocking: {b}" for b in blocking))
    sys.exit(1 if blocking else 0)
