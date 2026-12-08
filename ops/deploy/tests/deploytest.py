"""Test helpers for the deploy engine (importable: ops/deploy/tests is on the pytest pythonpath)."""

import textwrap


def module_toml(
    name: str, provides: dict[str, str] | None = None, requires: tuple[str, ...] = (), extra: str = ""
) -> str:
    lines = ["[module]", f'name = "{name}"', f"requires = {list(requires)!r}".replace("'", '"'), "", "[provides]"]
    lines += [f'"{k}" = "{v}"' for k, v in (provides or {}).items()]
    return "\n".join(lines) + "\n" + textwrap.dedent(extra)
