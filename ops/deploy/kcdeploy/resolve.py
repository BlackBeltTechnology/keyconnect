"""Turn a setup file into a plan: modules, settings, slots, start order (design D4, D5).

Settings layer (later wins): module defaults < setup.toml [settings] < the env file < the process environment
(only for names some layer already knows). Templates: `${NAME}` is a setting, `${slot:a.b}` a slot, `$$` a `$`.
A slot is filled by exactly one module (`provides`) or by setup.toml [slots]. A module depends on the provider of
every slot it requires or uses in a template; modules start in that order (setup order breaks ties), `down` runs
in reverse. Nothing here runs a hook or touches the host.
"""

import ipaddress
import os
import pathlib
import re
import tomllib
from dataclasses import dataclass, field

from kcdeploy import manifest
from kcdeploy.errors import DeployError
from kcdeploy.schema import validate

SETUP_FILE_LABEL = "setup.toml"
SLOT = r"[a-z][a-z0-9_-]*(?:\.[a-z0-9_-]+)*"
# ${slot:x} orders the module after x's provider; ${late:x} only reads the value (an address used after start)
TEMPLATE = re.compile(r"\$\$|\$\{slot:(" + SLOT + r")\}|\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$\{late:(" + SLOT + r")\}")
SETUP_SCHEMA = {
    "type": "object",
    "required": ["setup"],
    "additionalProperties": False,
    "properties": {
        "setup": {
            "type": "object",
            "required": ["name", "modules"],
            "additionalProperties": False,
            "properties": {
                "name": {"type": "string"},
                "description": {"type": "string"},
                "modules": {"type": "array", "items": {"type": "string"}},
                "env_file": {"type": "string"},
            },
        },
        "settings": {
            "type": "object",
            "additionalProperties": False,
            "patternProperties": {"^[A-Za-z_][A-Za-z0-9_]*$": {"type": "string"}},
        },
        "slots": {
            "type": "object",
            "additionalProperties": False,
            "patternProperties": {"^" + SLOT + "$": {"type": "string"}},
        },
    },
}
# Deprecated variables (one release): mapped onto their replacements, with a warning; both set = error.
OLD_PUBLIC = ("KEYCONNECT_SCHEME", "KEYCONNECT_HTTPS_PORT")
TRUST_SETTINGS = ("KEYCONNECT_TRUSTED_PROXIES", "KEYCONNECT_EDGE_PEERS")
HOSTNAME = re.compile(r"(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*", re.I)


@dataclass(frozen=True)
class Slot:
    value: str
    provider: str  # module name or SETUP_FILE_LABEL


@dataclass(frozen=True)
class Resolved:
    module: manifest.Module
    env: dict[str, str]
    publishes: tuple[str, ...]
    signed_images: tuple[str, ...] = ()


@dataclass
class Plan:
    setup_file: pathlib.Path
    name: str
    modules: list[Resolved]
    settings: dict[str, str]
    secrets: frozenset[str]
    slots: dict[str, Slot]
    warnings: list[str] = field(default_factory=list)

    def mask(self, text: str) -> str:
        for name in self.secrets:
            v = self.settings.get(name, "")
            if v:
                text = text.replace(v, "****")
        return text


SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|_KEY$")


def _env_file_keys(path: pathlib.Path, data: dict) -> set[str]:
    """Env-file settings named like a secret: masked even when no module declares them (a password used only in
    a [slots] URL for an external service)."""
    f = path.parent / (data["setup"].get("env_file") or ".env")
    return {k for k in read_env_file(f) if SECRET_NAME.search(k)} if f.is_file() else set()


def read_env_file(path: pathlib.Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for n, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ").strip()
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key.strip()):
            raise DeployError(f"{path}:{n}: not KEY=VALUE")
        value = value.lstrip()
        if value[:1] in ("'", '"') and value.find(value[0], 1) > 0:  # quoted: the value is what the quotes hold
            value = value[1 : value.find(value[0], 1)]
        else:  # unquoted: ` #` starts a comment (Docker Compose's .env rule)
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        values[key.strip()] = value
    return values


def _load_setup(path: pathlib.Path) -> dict:
    if not path.is_file():
        raise DeployError(f"no setup file at {path} (start from an example in docs/deploy/examples/)")
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise DeployError(f"{path}: not valid TOML: {e}") from None
    errors = validate(data, SETUP_SCHEMA)
    if errors:
        raise DeployError(f"{path}: invalid setup:\n  " + "\n  ".join(errors))
    if not data["setup"]["modules"]:
        raise DeployError(f"{path}: setup.modules lists no modules")
    return data


def _settings(path: pathlib.Path, data: dict, modules: list[manifest.Module]) -> tuple[dict[str, str], list[str]]:
    values: dict[str, str] = {}
    owner: dict[str, str] = {}
    for m in modules:
        for s in m.settings.values():
            if s.default is None:
                continue
            if s.name in values and values[s.name] != s.default:
                raise DeployError(
                    f"setting {s.name} has different defaults in modules {owner[s.name]} ({values[s.name]!r}) "
                    f"and {m.name} ({s.default!r}); set it in {SETUP_FILE_LABEL} [settings]"
                )
            values[s.name], owner[s.name] = s.default, m.name
    values.update(data.get("settings", {}))
    env_name = data["setup"].get("env_file")
    env_path = path.parent / (env_name or ".env")
    if env_path.is_file():
        values.update(read_env_file(env_path))
    elif env_name:
        raise DeployError(f"{path}: env_file {env_path} does not exist")
    declared = {s for m in modules for s in m.settings}
    for k in set(values) | declared | set(OLD_PUBLIC) | ENGINE_SETTINGS:
        if k in os.environ:  # set but empty counts too: `KEYCONNECT_EDGE_BIND_HTTP=` turns a published port off
            values[k] = os.environ[k]
    if "KEYCONNECT_OFFLINE" in values or "KEYCONNECT_OFFLINE" in os.environ:
        raise DeployError(
            "KEYCONNECT_OFFLINE is set by deploy.sh itself once a checked offline image set is loaded; to install "
            "offline set KEYCONNECT_OFFLINE_IMAGES=<image set> (remove KEYCONNECT_OFFLINE from the setup, .env and "
            "environment)"
        )
    warnings = _map_old(values)
    if values.get("KEYCONNECT_VERSION") and not values.get("KEYCONNECT_IMAGE_TAG"):
        values["KEYCONNECT_IMAGE_TAG"] = values["KEYCONNECT_VERSION"]  # the tag compose runs is the tag verified
    if values.get("KEYCONNECT_INSTALLERS", "image") != "none" and values.get("KEYCONNECT_IMAGE_TAG"):
        registry = values.get("KEYCONNECT_REGISTRY", "ghcr.io/blackbelttechnology")
        values["KEYCONNECT_INSTALLERS_IMAGE"] = f"{registry}/keyconnect-installers:{values['KEYCONNECT_IMAGE_TAG']}"
    else:
        values["KEYCONNECT_INSTALLERS_IMAGE"] = ""
    warnings += _local_images(values.get("KEYCONNECT_LOCAL_IMAGES", ""))
    for m in modules:
        for s in m.settings.values():
            if s.required and not values.get(s.name):
                hint = f". {s.missing_hint}" if s.missing_hint else ""
                raise DeployError(
                    f"setting {s.name} is required by module {m.name} ({s.doc or 'no doc'}) and not set{hint}"
                )
            if s.warn_empty and not values.get(s.name) and f"{s.name} is not set: {s.warn_empty}" not in warnings:
                warnings.append(f"{s.name} is not set: {s.warn_empty}")
    _consistency(values)
    return values, warnings


# Settings the engine itself reads (the environment overrides them like module settings).
ENGINE_SETTINGS = frozenset(
    {
        "KEYCONNECT_TLS_LOCAL_CERTS",
        "KEYCONNECT_PUBLIC_URL",
        "KEYCONNECT_LOCAL_IMAGES",
        "KEYCONNECT_IMAGE_TAG",
        "KEYCONNECT_OFFLINE_IMAGES",
        "KEYCONNECT_COSIGN",
        "KEYCONNECT_COSIGN_KEY",
        "KEYCONNECT_COSIGN_IDENTITY",
        "KEYCONNECT_VERIFY_CA",
        "KEYCONNECT_VERIFY_CONNECT",
        "KEYCONNECT_DEPLOY_HEALTH_TIMEOUT",
        "KEYCONNECT_READY_PORT",
        "KEYCONNECT_BODY_CAP_DEFAULT",
        "KEYCONNECT_BODY_CAP_INFERENCE",
    }
)
# One image path part Docker can never read as a registry host: no dot, no port, not localhost.
LOCAL_PREFIX = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")


def is_local_name(prefix: str) -> bool:
    return bool(LOCAL_PREFIX.fullmatch(prefix)) and "." not in prefix and prefix != "localhost"


def _local_images(prefix: str) -> list[str]:
    """KEYCONNECT_LOCAL_IMAGES=<prefix>: images under <prefix>/ are local builds, not signature-checked."""
    if not prefix:
        return []
    if not is_local_name(prefix):
        raise DeployError(
            f"KEYCONNECT_LOCAL_IMAGES={prefix!r} is not a local image prefix: use one name without '.', ':' or '/' "
            "(e.g. keyconnect-local), never a registry; images from a registry are always signature-checked"
        )
    return [
        f"KEYCONNECT_LOCAL_IMAGES={prefix}: images under {prefix}/ are local builds and are not signature-checked; "
        "not for production unless you build and trust those images yourself"
    ]


def _map_old(v: dict[str, str]) -> list[str]:
    warnings: list[str] = []
    old = [k for k in OLD_PUBLIC if v.get(k)]
    if old:
        if v.get("KEYCONNECT_PUBLIC_URL"):
            raise DeployError(
                f"{' and '.join(old)} and KEYCONNECT_PUBLIC_URL are both set; keep only KEYCONNECT_PUBLIC_URL"
            )
        scheme = v.get("KEYCONNECT_SCHEME") or "https"
        port = v.get("KEYCONNECT_HTTPS_PORT", "")
        suffix = f":{port}" if scheme == "https" and port and port != "443" else ""
        v["KEYCONNECT_PUBLIC_URL"] = f"{scheme}://{v.get('KEYCONNECT_DOMAIN', '')}{suffix}"
        warnings += [f"{k} is deprecated: set KEYCONNECT_PUBLIC_URL (now {v['KEYCONNECT_PUBLIC_URL']})" for k in old]
    if v.get("KEYCONNECT_TLS_LOCAL_CERTS"):
        if v.get("KEYCONNECT_TLS"):
            raise DeployError("KEYCONNECT_TLS_LOCAL_CERTS and KEYCONNECT_TLS are both set; keep only KEYCONNECT_TLS")
        v["KEYCONNECT_TLS"] = "internal"
        warnings.append("KEYCONNECT_TLS_LOCAL_CERTS is deprecated: set KEYCONNECT_TLS=internal")
    return warnings


def _consistency(v: dict[str, str]) -> None:
    for name in TRUST_SETTINGS:
        # split as the edges read it (Caddy and nginx take whitespace, the engine commas): each entry a network or
        # a host name, never wide enough (or together) to trust everyone
        for entry in filter(None, re.split(r"[,\s]+", v.get(name, ""))):
            try:
                net = ipaddress.ip_network(entry, strict=False)
            except ValueError:
                if not HOSTNAME.fullmatch(entry) or entry.isdigit() or "/" in entry or "_" in entry:
                    raise DeployError(f"{name} contains {entry!r}: not an IP network or a host name") from None
                continue  # a host name (edge peers)
            if net.prefixlen < (8 if net.version == 4 else 16):
                raise DeployError(
                    f"{name} contains {entry}: a range this wide (shorter than /8, IPv6 /16) lets almost any client "
                    "fake its IP; list your proxies' own ranges"
                )
    if v.get("KEYCONNECT_TLS") == "off" and v.get("KEYCONNECT_EDGE_SCHEME") == "https":
        raise DeployError(
            "KEYCONNECT_TLS=off contradicts KEYCONNECT_EDGE_SCHEME=https: an https listener needs a certificate"
        )


def _slot_refs(text: str) -> list[str]:
    return [m.group(1) for m in TEMPLATE.finditer(text) if m.group(1)]


def render(text: str, settings: dict[str, str], slots: dict[str, Slot], where: str) -> str:
    def sub(m: re.Match[str]) -> str:
        if m.group(0) == "$$":
            return "$"
        slot = m.group(1) or m.group(3)
        if slot:
            if slot not in slots:
                raise DeployError(f"slot {slot} used by {where} is not filled")
            return slots[slot].value
        name = m.group(2)
        if name not in settings:
            raise DeployError(f"setting {name} used by {where} is not set or declared")
        return settings[name]

    return TEMPLATE.sub(sub, text)


def _order(modules: list[manifest.Module], provider: dict[str, str]) -> list[manifest.Module]:
    needs: dict[str, set[str]] = {}
    for m in modules:
        refs = set(m.requires)
        for text in (*m.provides.values(), *m.env.values(), *m.publishes, *m.signed_images):
            refs.update(_slot_refs(text))
        for slot in refs:
            if slot not in provider:
                raise DeployError(
                    f"slot {slot} is required by module {m.name} but no module or {SETUP_FILE_LABEL} [slots] fills it"
                )
        needs[m.name] = {provider[s] for s in refs if provider[s] not in (m.name, SETUP_FILE_LABEL)}
    done: list[manifest.Module] = []
    left = list(modules)
    while left:
        ready = [m for m in left if needs[m.name] <= {d.name for d in done}]
        if not ready:
            raise DeployError("slot dependency cycle between modules: " + ", ".join(m.name for m in left))
        done.append(ready[0])
        left.remove(ready[0])
    return done


def plan(setup_file: pathlib.Path | str) -> Plan:
    path = pathlib.Path(setup_file).resolve()
    data = _load_setup(path)
    modules = [manifest.load(path.parent / rel) for rel in data["setup"]["modules"]]
    names = [m.name for m in modules]
    if len(set(names)) != len(names):
        raise DeployError(f"{path}: two modules share a name: {names}")
    settings, warnings = _settings(path, data, modules)
    provider: dict[str, str] = {s: SETUP_FILE_LABEL for s in data.get("slots", {})}
    for m in modules:
        for s in m.provides:
            if s in provider:
                raise DeployError(f"slot {s} is provided by both {provider[s]} and {m.name}; keep one")
            provider[s] = m.name
    ordered = _order(modules, provider)
    slots: dict[str, Slot] = {}
    for s, text in data.get("slots", {}).items():
        slots[s] = Slot(render(text, settings, {}, f"{SETUP_FILE_LABEL} [slots]"), SETUP_FILE_LABEL)
    for m in ordered:  # every slot first: a ${late:...} may read a module that starts later
        for s, text in m.provides.items():
            slots[s] = Slot(render(text, settings, slots, f"module {m.name}"), m.name)
    resolved: list[Resolved] = []
    for m in ordered:
        env = {k: render(v, settings, slots, f"module {m.name}") for k, v in m.env.items()}
        rendered = (render(p, settings, slots, f"module {m.name}") for p in m.publishes)
        publishes = tuple(p for p in rendered if p)  # an optional bind left empty is not published
        rendered_images = (render(i, settings, slots, f"module {m.name}") for i in m.signed_images)
        images = tuple(i for i in rendered_images if i)  # an image the settings switch off is not checked
        resolved.append(Resolved(m, env, publishes, images))
    declared_secret = {s.name for m in modules for s in m.settings.values() if s.secret}
    secrets = frozenset(declared_secret | _env_file_keys(path, data))  # secrets live in the env file
    return Plan(path, data["setup"]["name"], resolved, settings, secrets, slots, warnings)
