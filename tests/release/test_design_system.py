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


def test_an_icon_id_draws_one_icon() -> None:
    seen: dict[str, str] = {}
    for f in SPRITES:
        for icon, body in re.findall(r'<symbol[^>]*id="(i-[^"]+)"[^>]*>(.*?)</symbol>', f.read_text(), re.S):
            body = re.sub(r"\s+", "", body)
            assert seen.setdefault(icon, body) == body, f"{icon} differs in {f.relative_to(ROOT)}"
    assert "i-key" in seen


def test_shared_patterns_use_tokens_only() -> None:
    css = re.sub(r"/\*.*?\*/", "", (ROOT / "mockups/admin-surfaces/styles/system.css").read_text(), flags=re.S)
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|hsl)a?\(", css)
