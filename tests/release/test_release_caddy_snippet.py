"""modular-server-deployment 6.1 (design D7): the Caddy rules live in one importable file, keyconnect.caddy; a
Caddyfile holds the global block (which Caddy allows only first, so it cannot import a snippet) and site blocks.
The global error-log redaction list is therefore written out and must equal the snippet's list."""

import pathlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SNIPPET = ROOT / "docs/deploy/examples/_shared/caddy/keyconnect.caddy"
CADDYFILES = [
    ROOT / "docs/deploy/examples/_shared/modules/edge-caddy/Caddyfile",
    ROOT / "docs/deploy/examples/caddy-edge-import/Caddyfile",
]
CADDY = "caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0"


def _fields(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if re.match(r"\s*(request|resp_headers)>", line)]


def _block(text: str, opener: str) -> str:
    i = text.index(opener)
    depth, j = 0, text.index("{", i)
    for k in range(j, len(text)):
        depth += {"{": 1, "}": -1}.get(text[k], 0)
        if depth == 0:
            return text[j : k + 1]
    raise AssertionError(f"unbalanced block after {opener!r}")


def test_snippet_defines_no_site_and_no_global_block():
    text = SNIPPET.read_text()
    tops = [line for line in text.splitlines() if line and not line.startswith(("#", "\t", "}"))]
    assert all(line.startswith("(keyconnect_") for line in tops), tops


@pytest.mark.parametrize("caddyfile", CADDYFILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_global_error_log_redacts_exactly_the_snippet_fields(caddyfile):
    want = _fields(_block(SNIPPET.read_text(), "(keyconnect_log_fields)"))
    assert want
    text = caddyfile.read_text()
    assert text.lstrip().startswith(("#", "{")) and "import keyconnect.caddy" in text
    first = text.index("{")
    assert text.index("import keyconnect.caddy") > first, "the global block must come first"
    assert _fields(_block(text, "log default")) == want
    # a front proxy that appends to a client-sent X-Forwarded-For: read it right to left (contract: right-most
    # address that is not a trusted proxy)
    assert "trusted_proxies_strict" in _block(text, "servers")


@pytest.mark.parametrize("path", [SNIPPET, *CADDYFILES], ids=lambda p: str(p.relative_to(ROOT)))
def test_caddy_fmt_clean(path):
    r = subprocess.run(
        ["docker", "run", "--rm", "-v", f"{path}:/f:ro", CADDY, "caddy", "fmt", "/f"],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.stdout == path.read_text(), r.stderr[-500:]
