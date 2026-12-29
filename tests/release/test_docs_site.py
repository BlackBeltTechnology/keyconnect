"""Docs site integrity (group-admins-and-admin-plugin 6.12): the MkDocs site builds strictly, every published page is
in the nav, and the rendered HTML has no unrendered Markdown, broken images or broken internal links."""

import html
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

# Patterns that only appear in rendered HTML when Markdown failed to render (code blocks are stripped first).
UNRENDERED = {
    "task list item": r"<li>\s*\[[ xX]\]",
    "admonition": r"(^|>)\s*(!!!|\?\?\?\+?) \w",
    "content tab": r"(^|>)\s*=== (&quot;|\")",
    "code fence": r"```",
    "bold": r"(?<![\w*])\*\*[^*<\n]+\*\*",
    "table row": r"<p>\s*\|[^<]*\|",
    "attribute list": r"\{:?\s*[.#][\w-]+[^}]*\}|\{ loading=",
    "link": r"\[[^\]<\n]{1,80}\]\([^)\s]+\)",
    "heading": r"<p>#{1,6} ",
    "list inside a paragraph": r"<p>[^<]*(?:<[^/][^>]*>[^<]*</[^>]+>[^<]*)*\n\s*(?:[-*+]|\d+\.) \S",
}


class _Loader(yaml.SafeLoader):
    pass


_Loader.add_multi_constructor("tag:yaml.org,2002:python/", lambda loader, suffix, node: None)


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("site")
    run = subprocess.run(
        ["mkdocs", "build", "--strict", "--site-dir", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "NO_MKDOCS_2_WARNING": "1"},
    )
    assert run.returncode == 0, f"mkdocs build --strict failed:\n{run.stderr[-4000:]}"
    return out


def _config() -> dict:
    return yaml.load((ROOT / "mkdocs.yml").read_text(), Loader=_Loader)


def _nav_files(node) -> set[str]:
    if isinstance(node, str):
        return {node} if node.endswith(".md") else set()
    if isinstance(node, list):
        return set().union(*(_nav_files(n) for n in node)) if node else set()
    if isinstance(node, dict):
        return set().union(*(_nav_files(v) for v in node.values()))
    return set()


def _excluded(rel: str, patterns: list[str]) -> bool:
    name = rel.rsplit("/", 1)[-1]
    for raw in patterns:
        p = raw.strip()
        if not p:
            continue
        if p.endswith("/") and (rel.startswith(p) or f"/{p}" in f"/{rel}"):
            return True
        if Path(rel).match(p) or Path(name).match(p):
            return True
    return False


def test_every_published_page_is_in_the_nav():
    cfg = _config()
    patterns = (cfg.get("exclude_docs") or "").splitlines()
    nav = _nav_files(cfg["nav"])
    published = {
        p.relative_to(DOCS).as_posix()
        for p in DOCS.rglob("*.md")
        if not _excluded(p.relative_to(DOCS).as_posix(), patterns)
    }
    # Example READMEs are reached from the examples index, not listed one by one.
    orphans = sorted(p for p in published - nav if not re.fullmatch(r"deploy/examples/.+/README\.md", p))
    assert not orphans, f"pages missing from mkdocs.yml nav: {orphans}"
    missing = sorted(p for p in nav if not (DOCS / p).is_file())
    assert not missing, f"nav entries without a file: {missing}"


def _article(page: Path) -> str:
    m = re.search(r"<article[^>]*>(.*)</article>", page.read_text(), re.S)
    return m.group(1) if m else ""


def test_no_unrendered_markdown(site: Path):
    hits = []
    for page in sorted(site.rglob("index.html")):
        body = re.sub(r"<pre.*?</pre>|<code>.*?</code>", "", _article(page), flags=re.S)
        for name, pattern in UNRENDERED.items():
            m = re.search(pattern, body, re.M)
            if m:
                text = html.unescape(re.sub(r"<[^>]+>", "", body[max(0, m.start() - 40) : m.end() + 40]))
                hits.append(f"{page.relative_to(site)}: unrendered {name}: …{' '.join(text.split())[:120]}…")
    assert not hits, "\n".join(hits)


def test_images_and_internal_links_resolve(site: Path):
    broken = []
    for page in sorted(site.rglob("index.html")):
        body = _article(page)
        refs = re.findall(r'<img[^>]+src="([^"]+)"', body) + re.findall(r'<a[^>]+href="([^"#?]+)', body)
        for ref in refs:
            if ref.startswith(("http://", "https://", "mailto:", "data:")):
                continue
            target = (page.parent / ref).resolve()
            if not (target.exists() or (target / "index.html").exists()):
                broken.append(f"{page.relative_to(site)} -> {ref}")
    assert not broken, "\n".join(broken)


def test_user_pages_have_no_em_dashes():
    # House style for user docs (see docs/AGENTS.md); history and research notes are excluded from the site.
    cfg = _config()
    patterns = (cfg.get("exclude_docs") or "").splitlines()
    bad = [
        p.relative_to(DOCS).as_posix()
        for p in DOCS.rglob("*.md")
        if not _excluded(p.relative_to(DOCS).as_posix(), patterns) and "\u2014" in p.read_text()
    ]
    assert not bad, f"em-dashes in user docs: {bad}"


def test_compose_run_commands_name_the_compose_files():
    """`docker compose -p <project> run` needs the compose files (deploy.sh keeps none on disk): the move-server drill
    found the documented restore failing with "no configuration file provided". `$F` comes from `deploy.sh export`."""
    for page in (ROOT / "docs").rglob("*.md"):
        if "research" in page.parts:
            continue
        for block in re.findall(r"```bash\n(.*?)```", page.read_text(), re.S):
            runs = re.findall(r"docker compose -p \S+([^\n]*?) run ", block)
            assert all("$F" in r for r in runs), page
            assert not runs or "deploy.sh export" in block, page
