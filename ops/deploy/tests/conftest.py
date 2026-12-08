"""Helpers: write modules and setups into tmp dirs."""

import pathlib
import textwrap

import pytest


def write(path: pathlib.Path, text: str, mode: int | None = None) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip())
    if mode is not None:
        path.chmod(mode)
    return path


HOOK = "#!/bin/sh\nexit 0\n"


@pytest.fixture
def make_module(tmp_path):
    def make(name: str, toml: str, hooks: tuple[str, ...] = ()) -> pathlib.Path:
        d = tmp_path / "modules" / name
        write(d / "module.toml", toml)
        for h in hooks:
            write(d / "hooks" / h, HOOK, 0o755)
        return d

    return make


@pytest.fixture
def make_setup(tmp_path, make_module):
    """make_setup({name: module_toml}, settings=..., slots=..., env="K=V\\n") -> setup.toml path."""

    def make(
        modules: dict[str, str],
        settings: dict[str, str] | None = None,
        slots: dict[str, str] | None = None,
        env: str | None = None,
        hooks: tuple[str, ...] = (),
    ) -> pathlib.Path:
        for name, toml in modules.items():
            make_module(name, toml, hooks=hooks)
        lines = ["[setup]", 'name = "test"', "modules = [" + ", ".join(f'"modules/{n}"' for n in modules) + "]"]
        if settings:
            lines += ["", "[settings]"] + [f'{k} = "{v}"' for k, v in settings.items()]
        if slots:
            lines += ["", "[slots]"] + [f'"{k}" = "{v}"' for k, v in slots.items()]
        if env is not None:
            write(tmp_path / ".env", env)
        return write(tmp_path / "setup.toml", "\n".join(lines) + "\n")

    return make


RECORD_HOOK = """#!/bin/sh
echo "$KC_DEPLOY_MODULE $KC_DEPLOY_HOOK $*" >> "$KC_TEST_LOG"
{body}
"""


@pytest.fixture
def recording(tmp_path, monkeypatch):
    """Hooks that append '<module> <hook> <argv>' to a log; returns (hook_text(body), read_log())."""
    log = tmp_path / "hooks.log"
    monkeypatch.setenv("KC_TEST_LOG", str(log))

    def hook(body: str = "exit 0") -> str:
        return RECORD_HOOK.format(body=body)

    def calls() -> list[str]:
        return log.read_text().splitlines() if log.exists() else []

    return hook, calls
