"""Conformance families (protocol-conformance "One endpoint, openai-responses for every model"): the key of each
live conformance run (`tests/conformance/test_families.py`), its display name (the entry in the chat completions
families file, `.github/scripts/conformance_families.py` `NAMES`) and the provider prefixes of the model ids it
serves. Account types sharing a prefix (`claude`, `anthropic_api`) count together. WP-gateway."""

import json
import logging
from dataclasses import dataclass
from pathlib import Path

import anyio

from .. import settings as settings_mod

log = logging.getLogger(__name__)
LEGACY_FAMILIES_FILE = Path("/etc/keyconnect/chat-completions-families.json")  # where images baked it before
_warned: set[tuple[str, str]] = set()  # (kind, path) warnings already logged


@dataclass(frozen=True)
class Family:
    name: str
    prefixes: tuple[str, ...]


FAMILIES: dict[str, Family] = {
    "claude": Family("Claude", ("anthropic",)),
    "openai": Family("OpenAI", ("openai",)),
    "gemini": Family("Gemini", ("google",)),
    "deepseek": Family("DeepSeek", ("deepseek",)),
    "kimi": Family("Kimi", ("moonshotai",)),
    "glm": Family("GLM", ("zai",)),
}


def family_for(model_id: str) -> str | None:
    """Conformance family key of a provider-prefixed model id, or None."""
    prefix = model_id.split("/", 1)[0]
    return next((k for k, f in FAMILIES.items() if prefix in f.prefixes), None)


def chat_families() -> list[str]:
    """Display names in the chat completions families file (`KEYCONNECT_CHAT_FAMILIES_FILE`, baked into the image
    from the live conformance run; dev builds ship `[]`). Missing or malformed: none. A missing file warns once per
    process; if only the old `/etc/keyconnect` path exists it is used, with a warning to set the setting."""
    path = Path(settings_mod.load().chat_families_file)
    if not path.exists() and path != LEGACY_FAMILIES_FILE and LEGACY_FAMILIES_FILE.exists():
        _warn_once(
            "legacy", path, "%s not found; using %s, set KEYCONNECT_CHAT_FAMILIES_FILE", path, LEGACY_FAMILIES_FILE
        )
        path = LEGACY_FAMILIES_FILE
    try:
        got = json.loads(path.read_text())
    except FileNotFoundError:
        _warn_once("missing", path, "chat completions families file %s not found; no family is listed", path)
        return []
    except (OSError, ValueError) as e:
        _warn_once("unreadable", path, "unreadable %s: %s", path, e)
        return []
    if not isinstance(got, list) or not all(isinstance(x, str) for x in got):
        _warn_once("malformed", path, "%s is not a list of family names", path)
        return []
    return got


def _warn_once(kind: str, path: Path, msg: str, *args: object) -> None:
    """One warning per (kind, path) per process: the file is read on every /v1/models call."""
    if (kind, str(path)) not in _warned:
        _warned.add((kind, str(path)))
        log.warning(msg, *args)


async def chat_families_async() -> frozenset[str]:
    """`chat_families()` off the event loop, once per request."""
    return frozenset(await anyio.to_thread.run_sync(chat_families))
