"""gateway-runtime "Every offered provider is swept before a release" (change align-conversation-id): every provider
people can connect, asked once per dialect, streamed and not, in the built LiteLLM image without network. The request
that would go out is the same with and without the conversation id, except where `expected.json` says a provider takes
one. An offered provider that sends nothing in any form fails, unless the missing network is why. A LiteLLM update that
drops, moves or adds a session header stops the release here."""

import collections
import json
import pathlib
import re
import shutil
import subprocess

import pytest
from kcstack import COMPOSE, IMAGE_TAG, wait_until

HERE = pathlib.Path(__file__).parent / "provider_sweep"
EXPECTED = json.loads((HERE / "expected.json").read_text())
COMBINATIONS = [(d, s) for d in ("chat", "responses", "messages") for s in ("whole", "stream")]
SQL = "select distinct on (id) definition from provider_definitions where active order by id, version desc"
IDS = re.compile(r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}")
PER_REQUEST = {"authorization", "x-amz-date", "date", "x-date", "content-length", "sweep-case", "sweep-session"}
SESSION = "0199aaaa-5555-4000-8000-000000000001"

Sent = dict[tuple[str, str, str], dict[str, list[dict]]]


def grouped(wire: list[dict]) -> Sent:
    """(provider, dialect, stream) -> "with" / "without" -> the last request of each model."""
    last = {}
    for w in wire:
        if w["case"]:
            provider, model, dialect, stream, mode = w["case"].split("|")
            last[provider, model, dialect, stream, mode] = w
    out: Sent = collections.defaultdict(lambda: {"with": [], "without": []})
    for (provider, _, dialect, stream, mode), w in sorted(last.items()):
        out[provider, dialect, stream][mode].append(w)
    return out


def places(w: dict) -> dict[str, str]:
    """Every header and the body of a request, ids of the request itself blanked."""

    def plain(v: str) -> str:
        return SESSION if v == SESSION else IDS.sub("<id>", v.replace(SESSION, "<session>"))

    out = {f"header {k}": plain(v) for k, v in w["headers"].items() if k not in PER_REQUEST}
    body = re.sub(r'"(created|timestamp|date)": ?\d+', "", plain(w["body"]))
    return {**out, "url": plain(w["url"]), "body": body}


def in_body(o: object, path: str = "body") -> list[str]:
    if isinstance(o, dict):
        return [p for k, v in o.items() for p in in_body(v, f"{path}.{k}")]
    return [path] if o == SESSION else []


def problems(sent: Sent, providers: set[str], expected: dict) -> list[str]:
    out = []
    for p in sorted(providers):
        mute = not any(sent.get((p, *c), {}).get("without") for c in COMBINATIONS)
        if mute and "no network" not in expected["silent"].get(p, {}).get("why", ""):
            out.append(f"{p}: sends nothing in any form: skip it in accounts/generated.py")
            continue
        for dialect, stream in COMBINATIONS:
            at = f"{p} {dialect} {stream}"
            got = sent.get((p, dialect, stream), {"with": [], "without": []})
            if not got["with"] or not got["without"]:
                silent = expected["silent"].get(p, {}).get("where", [])
                if "all" not in silent and f"{dialect} {stream}" not in silent:
                    out.append(f"{at}: no request")
                continue
            want = expected["session"].get(p)
            for a, b in zip(got["without"], got["with"], strict=True):
                x, y = places(a), places(b)
                changed = {k for k in x.keys() | y.keys() if x.get(k) != y.get(k)}
                if "body" in changed and (found := in_body(json.loads(b["body"]))):
                    changed = changed - {"body"} | set(found)
                if changed != ({want} if want else set()):
                    out.append(f"{at}: expected {want or 'no change'}, got {', '.join(sorted(changed)) or 'none'}")
    return out


@pytest.fixture(scope="module")
def swept(tmp_path_factory) -> tuple[Sent, set[str]]:
    work = tmp_path_factory.mktemp("sweep")
    for name in ("hook.py", "run.py"):
        shutil.copy(HERE / name, work)
    psql = [*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", "keyconnect", "-tAc", SQL]
    rows: list[str] = []

    def read() -> bool:
        rows[:] = subprocess.run(psql, capture_output=True, text=True, check=True).stdout.splitlines()
        return len(rows) > 100  # the generated definitions follow the served model map at start

    assert wait_until(read, timeout=60), f"{len(rows)} provider definitions"
    (work / "definitions.jsonl").write_text("\n".join(rows))
    work.chmod(0o777)
    image = f"keyconnect/litellm:{IMAGE_TAG}"
    run = ["docker", "run", "--rm", "--network", "none", "-v", f"{work}:/x", "--entrypoint", "/app/.venv/bin/python"]
    subprocess.run([*run, image, "/x/run.py"], check=True, timeout=900)
    wire = [json.loads(line) for line in (work / "wire.jsonl").read_text().splitlines()]
    return grouped(wire), {json.loads(r)["id"] for r in rows} | set(EXPECTED["by_address"])


def test_every_provider_gets_the_conversation_or_no_change(swept):
    sent, providers = swept
    assert problems(sent, providers, EXPECTED) == []


def test_a_moved_header_is_named(swept):
    sent, providers = swept
    moved = {**EXPECTED, "session": {**EXPECTED["session"], "fireworks_ai": "header x-moved"}}
    found = problems(sent, providers, moved)
    assert found and all(f.startswith("fireworks_ai ") and "x-session-affinity" in f for f in found)
    unlisted = {**EXPECTED, "session": {k: v for k, v in EXPECTED["session"].items() if k != "opencode_go"}}
    assert problems(sent, providers, unlisted)[0].startswith("opencode_go chat whole: expected no change")


def test_the_expectations_name_offered_providers(swept):
    _, providers = swept
    assert set(EXPECTED["session"]) | set(EXPECTED["silent"]) <= providers
    assert all(v["why"] for v in EXPECTED["silent"].values())


def test_an_offered_provider_that_sends_nothing_fails_unless_the_network_is_why():
    silent = {
        "mute": {"where": ["all"], "why": "needs a field the form does not have"},
        "hub": {"where": ["all"], "why": "looks the model up first, no network here"},
    }
    found = problems({}, {"mute", "hub"}, {"session": {}, "silent": silent})
    assert found == ["mute: sends nothing in any form: skip it in accounts/generated.py"]
