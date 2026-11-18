"""Fails when any plugin source imports LiteLLM enterprise code, at any depth (lazy imports in functions too).
Usage: python .github/scripts/enterprise_scan.py [dir ...]   (default server/plugin/src). D1: unmodified LiteLLM,
no enterprise features."""

import ast
import sys
from pathlib import Path

BANNED = ("litellm_enterprise", "enterprise", "litellm.proxy.enterprise", "litellm.enterprise")


def banned(module: str) -> bool:
    return any(module == b or module.startswith(b + ".") for b in BANNED)


def scan(root: Path) -> list[str]:
    hits = []
    for f in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(), str(f))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in (
                "import_module",
                "__import__",
            ):
                names = [a.value for a in node.args[:1] if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            hits += [f"{f}:{node.lineno}: imports {n}" for n in names if banned(n)]
    return hits


if __name__ == "__main__":
    hits = [h for d in (sys.argv[1:] or ["server/plugin/src"]) for h in scan(Path(d))]
    print("\n".join(hits) or "enterprise scan: clean")
    sys.exit(1 if hits else 0)
