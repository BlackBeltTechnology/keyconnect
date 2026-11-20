"""LiteLLM's provider list, as data for keyconnect-api (subscription-accounts "Every LiteLLM provider is connectable").

`snapshot()` runs inside the pinned LiteLLM image (`model-map-init`, next to the bundled map) and reads only
LiteLLM's own static data: `provider_list`, `LITELLM_CHAT_PROVIDERS`, the openai-like JSON registry
(`base_url`, `api_key_env`), the bundled cost map (which providers have chat models) and the Admin UI's
`proxy/public_endpoints/provider_create_fields.json` (the credential fields LiteLLM documents per provider).
The default api base comes from `get_llm_provider`, which is static for every provider except the ones with
their own login (`chatgpt`, `github_copilot`: never asked). Everything runs under `no_network()`: any socket,
DNS lookup or `validate_environment` call raises, so a LiteLLM code path that would reach a provider fails
instead of calling it.
"""

import contextlib
import importlib.util
import json
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

CREATE_FIELDS = Path("proxy") / "public_endpoints" / "provider_create_fields.json"
OWN_LOGIN = frozenset({"chatgpt", "github_copilot"})  # LiteLLM runs a device login for these: never touched


class NetworkBlocked(RuntimeError):
    pass


def _blocked(*_a: Any, **_k: Any) -> Any:
    raise NetworkBlocked("network access during the provider snapshot")


@contextlib.contextmanager
def no_network() -> Iterator[None]:
    """Sockets, DNS and LiteLLM's environment validation raise inside the block."""
    import litellm

    saved = (socket.socket.connect, socket.create_connection, socket.getaddrinfo, litellm.validate_environment)
    socket.socket.connect = _blocked  # type: ignore[method-assign,assignment]
    socket.create_connection = _blocked
    socket.getaddrinfo = _blocked
    litellm.validate_environment = _blocked
    try:
        yield
    finally:
        socket.socket.connect = saved[0]  # type: ignore[method-assign]
        socket.create_connection, socket.getaddrinfo, litellm.validate_environment = saved[1:]


def _package_dir() -> Path:
    spec = importlib.util.find_spec("litellm")
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError("litellm is not installed")
    return Path(next(iter(spec.submodule_search_locations)))


def _default_base(provider: str) -> str | None:
    import litellm

    if provider in OWN_LOGIN:
        return None
    try:
        base = litellm.get_llm_provider(f"{provider}/x")[3]
    except Exception:  # unknown or model-specific providers: no static default
        return None
    return base if isinstance(base, str) and base.startswith(("http://", "https://")) else None


def snapshot() -> dict[str, Any]:
    """{litellm_version, providers: {id: {chat, openai_compatible, display_name, base_url, api_key_env, fields}}}."""
    import litellm
    from litellm.llms.openai_like.json_loader import JSONProviderRegistry

    pkg = _package_dir()
    with no_network():
        JSONProviderRegistry.load()
        names = sorted({getattr(p, "value", p) for p in litellm.provider_list})
        chat = {getattr(p, "value", p) for p in litellm.LITELLM_CHAT_PROVIDERS}
        compatible = set(litellm.openai_compatible_providers)
        bundled = json.loads((pkg / "model_prices_and_context_window_backup.json").read_text())
        chat |= {
            str(v.get("litellm_provider"))
            for v in bundled.values()
            if isinstance(v, dict) and v.get("mode") in ("chat", "responses")
        }
        forms: dict[str, dict[str, Any]] = {}
        for f in json.loads((pkg / CREATE_FIELDS).read_text()):
            forms.setdefault(f.get("litellm_provider"), f)  # the first entry per provider (LiteLLM's own order)
        out: dict[str, Any] = {}
        for p in names:
            j = JSONProviderRegistry.get(p)
            form = forms.get(p) or {}
            json_chat = j is not None and (not j.supported_endpoints or "/v1/chat/completions" in j.supported_endpoints)
            out[p] = {
                "chat": p in chat or json_chat,
                "openai_compatible": p in compatible or j is not None,
                "display_name": form.get("provider_display_name"),
                "base_url": j.base_url if j else _default_base(p),
                "api_key_env": j.api_key_env if j else None,
                "fields": form.get("credential_fields") if form else None,
            }
    return {"litellm_version": _version(), "providers": out}


def _version() -> str:
    from importlib.metadata import version

    return version("litellm")


def write(path: Path) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot(), sort_keys=True, indent=1))
    tmp.replace(path)
