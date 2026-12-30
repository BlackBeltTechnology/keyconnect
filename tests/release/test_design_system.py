"""One look on every surface (ui-contract.md, web-frontend "One visual system"): the copies of the design tokens are
identical and one icon id draws the same icon everywhere."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOKENS = ROOT / "server/web/public/styles/tokens.css"
SURFACES = ("client/ui", "ops/keycloak/theme/keyconnect/login/resources", "mockups/admin-surfaces")
SPRITES = [ROOT / "server/web/public/vendor/icons.svg", *(ROOT / s / "vendor/icons.svg" for s in SURFACES)]


@pytest.mark.parametrize("surface", SURFACES)
def test_tokens_are_the_same_file(surface: str) -> None:
    assert (ROOT / surface / "styles/tokens.css").read_bytes() == TOKENS.read_bytes()


@pytest.mark.parametrize(
    "copy, source",
    [
        ("client/ui/js/provider-mark.js", "server/web/src/lib/provider-mark.js"),
        ("client/ui/vendor/providers.svg", "server/web/public/vendor/providers.svg"),
    ],
)
def test_provider_logos_are_the_same_file(copy: str, source: str) -> None:
    assert (ROOT / copy).read_bytes() == (ROOT / source).read_bytes()


def test_an_icon_id_draws_one_icon() -> None:
    seen: dict[str, str] = {}
    for f in SPRITES:
        for icon, raw in re.findall(r'<symbol[^>]*id="(i-[^"]+)"[^>]*>(.*?)</symbol>', f.read_text(), re.S):
            body = re.sub(r"\s+", "", raw)
            assert seen.setdefault(icon, body) == body, f"{icon} differs in {f.relative_to(ROOT)}"
    assert "i-key" in seen


def test_shared_patterns_use_tokens_only() -> None:
    css = re.sub(r"/\*.*?\*/", "", (ROOT / "mockups/admin-surfaces/styles/system.css").read_text(), flags=re.S)
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|hsl)a?\(", css)


# The one Data Table, its placeholder until React has loaded, and a chart drawn as a grid (web-frontend "Every table
# sorts and filters by column").
TABLE_FILES = {"plugin/ui/data-table.jsx", "components/ui.js", "metrics/usage.jsx"}


def test_every_table_is_the_data_table() -> None:
    web = ROOT / "server/web/src"
    written = {
        f.relative_to(web).as_posix(): len(re.findall(r"<table\b", f.read_text()))
        for f in web.rglob("*.js*")
        if "vendor" not in f.parts
    }
    assert {name for name, n in written.items() if n} == TABLE_FILES
    assert all(written[name] == 1 for name in TABLE_FILES)
    client = [f for f in (ROOT / "client/ui").rglob("*") if f.suffix in {".js", ".html"} and "<table" in f.read_text()]
    assert not client, f"hand-written tables: {client}"
