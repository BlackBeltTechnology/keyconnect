"""Load and validate one module directory (`module.toml` + hooks; design D3)."""

import json
import os
import pathlib
import tomllib
from dataclasses import dataclass, field

from kcdeploy.errors import DeployError
from kcdeploy.schema import validate

SCHEMA_PATH = pathlib.Path(__file__).resolve().parents[1] / "module.schema.json"
HOOKS = ("preflight", "up", "down", "status", "logs", "backup", "export")


@dataclass(frozen=True)
class Setting:
    name: str
    default: str | None = None
    required: bool = False
    secret: bool = False
    doc: str = ""
    warn_empty: str = ""  # `check`/`plan` warn with this text when the setting is empty (never fails)
    missing_hint: str = ""  # a required setting's error adds this: what to set (e.g. on an upgrade) and why


@dataclass(frozen=True)
class Module:
    dir: pathlib.Path
    name: str
    description: str = ""
    requires: tuple[str, ...] = ()
    publishes: tuple[str, ...] = ()
    signed_images: tuple[str, ...] = ()
    settings: dict[str, Setting] = field(default_factory=dict)
    provides: dict[str, str] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    hooks: dict[str, pathlib.Path] = field(default_factory=dict)


def _schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


def load(directory: pathlib.Path | str) -> Module:
    d = pathlib.Path(directory).resolve()
    f = d / "module.toml"
    try:
        data = tomllib.loads(f.read_text())
    except FileNotFoundError:
        raise DeployError(f"{d}: no module.toml") from None
    except tomllib.TOMLDecodeError as e:
        raise DeployError(f"{d}: module.toml is not valid TOML: {e}") from None
    errors = validate(data, _schema())
    if errors:
        raise DeployError(f"{d}: invalid module.toml:\n  " + "\n  ".join(errors))
    hooks: dict[str, pathlib.Path] = {}
    for name, rel in data.get("hooks", {}).items():
        p = (d / rel).resolve()
        if d not in p.parents:
            raise DeployError(f"{d}: hooks.{name} '{rel}' is outside the module directory")
        if not p.is_file():
            raise DeployError(f"{d}: hooks.{name} '{rel}' does not exist")
        if not os.access(p, os.X_OK):
            raise DeployError(f"{d}: hooks.{name} '{rel}' is not executable (chmod +x)")
        hooks[name] = p
    m = data["module"]
    return Module(
        dir=d,
        name=m["name"],
        description=m.get("description", ""),
        requires=tuple(m.get("requires", ())),
        publishes=tuple(m.get("publishes", ())),
        signed_images=tuple(m.get("signed_images", ())),
        settings={k: Setting(name=k, **v) for k, v in data.get("settings", {}).items()},
        provides=dict(data["provides"]),
        env=dict(data.get("env", {})),
        hooks=hooks,
    )
