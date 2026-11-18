"""Spend-log contract test (protocol-conformance "Spend-log contract test", E190 / 4.25): LiteLLM's
`LiteLLM_SpendLogs` table, as declared by the installed LiteLLM's Prisma schema, still has the fields KeyConnect's
cost cross-check reads (key, model, tokens, cost, time; `kpi/crosscheck.py`). A bump that renames one fails here,
naming the field, so the bump PR cannot merge. No stack needed."""

import re
from pathlib import Path

import litellm

# field -> Prisma type the cross-check relies on
READ = {
    "api_key": "String",
    "model": "String",
    "prompt_tokens": "Int",
    "completion_tokens": "Int",
    "total_tokens": "Int",
    "spend": "Float",
    "startTime": "DateTime",
}


def spend_log_fields(schema: str) -> dict[str, str]:
    m = re.search(r"^model LiteLLM_SpendLogs \{(.*?)^\}", schema, re.S | re.M)
    assert m, "LiteLLM_SpendLogs model missing from the schema"
    out = {}
    for line in m.group(1).splitlines():
        parts = line.split()
        if len(parts) >= 2 and not parts[0].startswith(("//", "@@")):
            out[parts[0]] = parts[1].rstrip("?")
    return out


def contract_breaks(schema: str) -> list[str]:
    have = spend_log_fields(schema)
    return [f"{f} ({t})" for f, t in READ.items() if have.get(f) != t]


def _schema() -> str:
    return (Path(litellm.__file__).parent / "proxy" / "schema.prisma").read_text()


def test_installed_litellm_keeps_the_spend_log_fields():
    assert contract_breaks(_schema()) == []


def test_renamed_token_field_fails_naming_it():
    bumped = re.sub(r"^(\s*)completion_tokens(\s)", r"\1output_tokens\2", _schema(), flags=re.M)
    assert contract_breaks(bumped) == ["completion_tokens (Int)"]
