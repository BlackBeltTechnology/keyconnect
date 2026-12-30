"""Settings of a new server from a file (release-deployment "Settings file seeds a new server", design D34).

`seed.yaml` lies next to the config file (`KEYCONNECT_CONFIG_FILE`); without one the image's default file is used. It is
read on every start until the server has its first group (a file without groups does not use up the one chance), and
applied when it changed since the last time; once a group exists the admin site owns the values and the file is ignored.
The whole file is checked first: a mistake stops the start (`SeedError` names the field) and nothing is written. Groups,
rules, the invite link maximum, short names and timeouts are one transaction under an advisory lock, so of several
replicas one applies them. API-key providers need LiteLLM: they wait in the `settings` row `seed.providers` and a
background task connects them through the normal connect path.
"""

import asyncio
import contextlib
import hashlib
import logging
import os
import uuid
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit, settings
from .accounts import connect_form, definitions, logins, route_settings, shared
from .accounts import service as accounts_service
from .accounts.definitions import PRICE_PARAMS, SECRET_KINDS, Definition
from .accounts.scope import Actor
from .db.models import Account, AccountCredential, Group, GroupSharingRules, Setting
from .errors import KeyConnectError
from .groupadmin import links
from .identity import rules as sharing_rules
from .identity import service as identity_service
from .identity.membership import NAME_MAX

log = logging.getLogger("keyconnect.seed")
APPLIED = "seed.applied"
PROVIDERS = "seed.providers"
SOURCE = "settings file"
RETRY_S = 15.0
KEY_MESSAGE = "put the key in a file and name it in keyFile"
SECRET_FIELDS = {"key", "apiKey", "api_key", "secret", "password", "token"}
_state: dict[str, Any] = {}


class SeedError(RuntimeError):
    """A wrong settings file: one line per mistake, field path first, never a value that could be a key."""

    def __init__(self, path: Path, problems: list[str]):
        super().__init__(f"{path} is not valid, so nothing was set up:\n" + "\n".join(f"  {p}" for p in problems))
        self.problems = problems


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SeedGroup(_Strict):
    name: str
    rules: dict[str, Any] = {}


class Timeouts(_Strict):
    timeout: int | None = None
    streamTimeout: int | None = None


class Models(_Strict):
    shortNames: dict[str, str] = {}
    timeouts: dict[str, Timeouts] = {}


class SharedProvider(_Strict):
    provider: str
    name: str | None = None
    keyFile: str
    weeklyBudgetUsd: int | None = None
    groupCaps: dict[str, int] = {}
    fields: dict[str, str | int | float] = {}
    termsConfirmed: bool = False


class Seed(_Strict):
    version: int = Field(ge=1, le=1)
    inviteLinkMaxDays: int = links.DEFAULT_MAX_DAYS
    groups: list[SeedGroup] = []
    models: Models = Models()
    sharedProviders: list[SharedProvider] = []


def _where(loc: tuple[int | str, ...]) -> str:
    return "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in loc).lstrip(".")


def _problem(e: Any) -> str:
    loc = tuple(e["loc"])
    if e["type"] == "extra_forbidden":
        if loc[-1] in SECRET_FIELDS:
            return f"{_where(loc)}: {KEY_MESSAGE}"
        return f"{_where(loc)}: unknown field"
    return f"{_where(loc)}: {e['msg']}"  # pydantic's text never holds the value


def _yaml_problem(e: yaml.YAMLError) -> str:
    """The line, YAML's reason, and where the broken part begins (the mistake may be there)."""
    mark, start = getattr(e, "problem_mark", None), getattr(e, "context_mark", None)
    if mark is None:
        return "not valid YAML"
    # these two name a sign or a token kind, never a value of the file
    why = f" ({e.problem})" if isinstance(e, yaml.scanner.ScannerError | yaml.parser.ParserError) else ""
    since = f"; check from line {start.line + 1} on" if start and start.line != mark.line else ""
    return f"line {mark.line + 1}: not valid YAML{why}{since}"


def read(path: Path) -> Seed:
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, UnicodeDecodeError):
        raise SeedError(path, ["keyconnect-api can't read the file; make it readable (chmod 644)"]) from None
    except yaml.YAMLError as e:
        raise SeedError(path, [_yaml_problem(e)]) from None
    if not isinstance(data, dict):
        raise SeedError(path, ["the file must be a list of settings, starting with version: 1"])
    try:
        return Seed.model_validate({k: v for k, v in data.items() if v is not None})
    except ValidationError as e:
        raise SeedError(path, [_problem(x) for x in e.errors(include_input=False, include_url=False)]) from None


def key_path(folder: Path, name: str) -> Path | None:
    """The key file, only when it lies inside the settings folder (links are followed)."""
    p = (folder / name).resolve()
    return p if p.is_relative_to(folder.resolve()) else None


def _secret_field(d: Definition) -> str:
    """The form field `keyFile` fills: the API key, else the provider's first secret."""
    secrets = [f.name for f in d.form if f.kind in SECRET_KINDS]
    return "api_key" if "api_key" in secrets or not secrets else secrets[0]


def _group_problems(seed: Seed) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for i, g in enumerate(seed.groups):
        name = " ".join(g.name.split())
        if not name or len(name) > NAME_MAX:
            out.append(f"groups[{i}].name: 1 to {NAME_MAX} characters")
        if name.lower() in seen:
            out.append(f"groups[{i}].name: {name} is there twice")
        seen.add(name.lower())
        if unknown := sorted(set(g.rules) - set(sharing_rules.DEFAULTS)):
            out += [f"groups[{i}].rules.{k}: unknown field" for k in unknown]
        elif error := sharing_rules.validate({**sharing_rules.DEFAULTS, **g.rules}):
            out.append(f"groups[{i}].rules.{error}")  # starts with the field's name
    return out


def _model_problems(seed: Seed) -> list[str]:
    out: list[str] = []
    for name, target in seed.models.shortNames.items():
        if not name.strip() or "/" in name or len(name) > 64:
            out.append(f"models.shortNames.{name}: a short name is one word without a slash")
        if "/" not in target:
            out.append(f"models.shortNames.{name}: use the full model id, for example anthropic/claude-sonnet-4-5")
    for model, t in seed.models.timeouts.items():
        try:
            route_settings.check_timeouts(t.timeout, t.streamTimeout, route_settings.GATEWAY["timeout"])
        except route_settings.SettingsError as e:
            field = {"stream_timeout": "streamTimeout"}.get(e.field, e.field)
            out.append(f"models.timeouts.{model}.{field}: {e.message}")
    return out


def _provider_problems(seed: Seed, folder: Path, known: dict[str, Definition]) -> list[str]:
    out: list[str] = []
    names = {" ".join(g.name.split()) for g in seed.groups} | {shared.EVERY}
    for i, p in enumerate(seed.sharedProviders):
        at = f"sharedProviders[{i}]"
        d = known.get(p.provider)
        if d is None or d.login != "api_key" or d.plan not in logins.SHARED_PLANS:
            out.append(f"{at}.provider: no API-key provider has the id {p.provider[:64]}")
        else:
            form = {f.name: f for f in d.form}
            for f in p.fields:
                if f not in form:
                    out.append(f"{at}.fields.{f}: {d.name} has no such field")
                elif form[f].kind in SECRET_KINDS:
                    out.append(f"{at}.fields.{f}: {KEY_MESSAGE}")
                elif f in PRICE_PARAMS and (why := connect_form.price_problem(str(p.fields[f]))):
                    out.append(f"{at}.fields.{f}: {why}")
            out += [
                f"{at}.fields.{f.name}: {f.label} is missing"
                for f in d.form
                if f.required and f.kind not in SECRET_KINDS and f.name not in p.fields
            ]
            if d.needs_weekly_budget and not 1 <= (p.weeklyBudgetUsd or 0) <= 100_000:
                out.append(f"{at}.weeklyBudgetUsd: whole dollars from 1 to 100000")
            if not d.needs_weekly_budget and not p.termsConfirmed:
                out.append(
                    f"{at}.termsConfirmed: {d.name} is a personal plan; sharing it may break its terms. "
                    "Set termsConfirmed: true to accept that"
                )
        file = key_path(folder, p.keyFile)
        if file is None:
            out.append(f"{at}.keyFile: the file must be in the folder of seed.yaml")
        elif not file.is_file() or not file.stat().st_size:
            out.append(f"{at}.keyFile: {p.keyFile} is missing or empty")
        elif not os.access(file, os.R_OK):
            out.append(f"{at}.keyFile: keyconnect-api can't read {p.keyFile}; make it readable for user id 10001")
        for g, pct in p.groupCaps.items():
            if g not in names:
                out.append(f"{at}.groupCaps.{g}: no such group in this file")
            if not 0 <= pct <= 100:
                out.append(f"{at}.groupCaps.{g}: a whole percent from 0 to 100")
    return out


def problems(seed: Seed, folder: Path, known: dict[str, Definition]) -> list[str]:
    out = [] if seed.inviteLinkMaxDays in links.MAX_DAYS else ["inviteLinkMaxDays: 1, 7, 14 or 30"]
    return [*out, *_group_problems(seed), *_model_problems(seed), *_provider_problems(seed, folder, known)]


async def _is_new(session: AsyncSession) -> bool:
    """Never had a group (a deleted one counts: someone already worked here)."""
    return not await session.scalar(select(func.count()).select_from(Group))


def _fingerprint(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""  # read() reports it


async def _write(session: AsyncSession, seed: Seed, fingerprint: str) -> list[str]:
    """All settings, without committing. Returns the new group ids."""
    ids: dict[str, str] = {}
    for g in seed.groups:
        name, gid = " ".join(g.name.split()), str(uuid.uuid4())
        ids[name] = gid
        session.add(Group(id=gid, name=name))
    await session.flush()
    for g in seed.groups:
        full = {**sharing_rules.DEFAULTS, **g.rules}
        session.add(GroupSharingRules(group_id=ids[" ".join(g.name.split())], rules=full, raw=None, valid=True))
    await route_settings.store(session, links.SETTING, {"days": seed.inviteLinkMaxDays})
    if seed.models.shortNames:
        await route_settings.store(session, route_settings.SHORT_NAMES, dict(seed.models.shortNames))
    if seed.models.timeouts:
        wanted = {
            m: route_settings.timeouts({"timeout": t.timeout, "stream_timeout": t.streamTimeout})
            for m, t in seed.models.timeouts.items()
        }
        await route_settings.store(session, route_settings.MODEL_KEY, {m: t for m, t in wanted.items() if t})
    if seed.sharedProviders:
        waiting = [
            {**p.model_dump(), "groupCaps": {ids.get(g, g): pct for g, pct in p.groupCaps.items()}}
            for p in seed.sharedProviders
        ]
        await route_settings.store(session, PROVIDERS, {"waiting": waiting})
    await route_settings.store(session, APPLIED, {"version": seed.version, "sha256": fingerprint})
    audit.record(
        session,
        actor="keyconnect",
        action="settings.seed",
        source=SOURCE,
        object_type="settings",
        object_id=APPLIED,
        after={
            "groups": sorted(ids),
            "short_names": sorted(seed.models.shortNames),
            "shared_providers": [p.name or p.provider for p in seed.sharedProviders],
        },
    )
    return list(ids.values())


async def apply(sessions: Any, own: Path, default: Path) -> list[str] | None:
    """Seeds a new server from the operator's file, else checks nothing but the default. None: not applied."""
    async with sessions() as session, session.begin():
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('kc:seed'))"))
        if not await _is_new(session):
            if own.is_file():
                log.info("%s is ignored: this server is already set up, change its settings in the admin site", own)
            return None
        if not own.is_file() and not default.is_file():
            return None
        path = own if own.is_file() else default
        before, fingerprint = await session.get(Setting, APPLIED), _fingerprint(path)
        if before is not None and before.value.get("sha256") == fingerprint:
            return None  # the same file as at the last start: keep what an admin changed since
        seed = read(path)
        known = {d.id: d for d in await definitions.offered(session)}
        if found := problems(seed, path.parent, known):
            raise SeedError(path, found)
        if path == default:
            return None  # KeyConnect's own defaults: nothing to store, the first admin starts as usual
        ids = await _write(session, seed, fingerprint)
    log.info("settings loaded from %s: %d groups, %d shared providers", own, len(ids), len(seed.sharedProviders))
    return ids


# ------------------------------------------------------------------ providers shared with all groups
async def _waiting(session: AsyncSession, lock: bool = False) -> list[dict[str, Any]]:
    row = await session.get(Setting, PROVIDERS, with_for_update=lock, populate_existing=True)
    return list((row.value or {}).get("waiting") or []) if row is not None else []


async def _done(sessions: Any, entry: dict[str, Any], error: str | None) -> None:
    async with sessions() as session, session.begin():
        left = [e for e in await _waiting(session, lock=True) if e != entry]
        row = await session.get(Setting, PROVIDERS)
        assert row is not None
        row.value = {"waiting": left}
        if error is not None:
            audit.record(
                session,
                actor="keyconnect",
                action="settings.seed_provider",
                source=SOURCE,
                object_type="account",
                object_id=entry["provider"],
                after={"provider": entry["name"] or entry["provider"], "not_connected": error},
            )


async def _last(sessions: Any, entry: dict[str, Any]) -> None:
    """A provider nobody answers for goes behind the others, so it doesn't hold them up."""
    async with sessions() as session, session.begin():
        waiting = await _waiting(session, lock=True)
        row = await session.get(Setting, PROVIDERS)
        if row is not None and entry in waiting:
            row.value = {"waiting": [*(e for e in waiting if e != entry), entry]}


async def connect_waiting(deps: Any, folder: Path) -> int:
    """Connects the first waiting provider; returns how many are left. A refusal (wrong key) is logged, audited and
    dropped: an admin adds the provider in the admin site. LiteLLM or the provider not answering keeps it waiting."""
    async with deps.sessions() as session:
        waiting = await _waiting(session)
    if not waiting:
        return 0
    e = waiting[0]
    file = key_path(folder, e["keyFile"])
    error = None
    if file is None or not file.is_file():
        error = f"{e['keyFile']} is missing"
    else:
        who = Actor(user_id="keyconnect", is_admin=True, source=SOURCE)
        async with deps.sessions() as session:
            d = await definitions.active(session, e["provider"])
        field = _secret_field(d) if d is not None else "api_key"
        try:
            a = await shared.connect(
                deps,
                who,
                e["provider"],
                {**e["fields"], field: file.read_text().strip()},
                e["weeklyBudgetUsd"],
                label=e["name"],
                terms_confirmed=e["termsConfirmed"],
                managed=False,
            )
            if e["groupCaps"]:
                await shared.set_caps(deps.sessions, deps.redis, who, a.id, e["groupCaps"])
        except KeyConnectError as x:
            if x.status >= 500 or x.status == 429:
                raise
            if x.message == logins.NO_ANSWER:  # its server may still be starting
                await _last(deps.sessions, e)
                raise
            if x.status != 409:  # 409: connected before a restart
                error = x.message
    if error is not None:
        log.error("shared provider %s from the settings file was not connected: %s", e["name"] or e["provider"], error)
    await _done(deps.sessions, e, error)
    return len(waiting) - 1


async def _connect_loop(folder: Path) -> None:
    deps = accounts_service.get()
    me = uuid.uuid4().hex
    while True:
        left = 1
        try:
            if await deps.redis.set("kc:api:seed:lock", me, nx=True, ex=120):  # one replica at a time
                try:
                    left = await connect_waiting(deps, folder)
                finally:
                    if await deps.redis.get("kc:api:seed:lock") in (me, me.encode()):
                        await deps.redis.delete("kc:api:seed:lock")
            else:
                async with deps.sessions() as session:
                    left = len(await _waiting(session))
        except asyncio.CancelledError:
            raise
        except KeyConnectError as e:
            log.warning("a shared provider of the settings file is not connected yet, retrying: %s", e.message)
            await asyncio.sleep(RETRY_S)
            continue
        except Exception:
            log.warning("a shared provider of the settings file is not connected yet, retrying", exc_info=True)
            await asyncio.sleep(RETRY_S)
            continue
        if not left:
            return
        await asyncio.sleep(1)


async def start() -> None:
    s = settings.load()
    own = Path(s.config_file).parent / "seed.yaml"
    sessions = identity_service.get().sessions
    ids = await apply(sessions, own, Path(s.default_seed_file))
    if ids:
        member = identity_service.membership()
        for gid in ids:
            await member._group_effects(gid)  # LiteLLM team and redis-kc; a failure is retried by the reconcile
    async with sessions() as session:
        waiting = await _waiting(session)
    if waiting and not own.is_file():  # another replica has the folder with the key files: leave them to it
        log.warning("%d shared providers of the settings file wait for a server that has it", len(waiting))
    elif waiting:
        _state["task"] = asyncio.create_task(_connect_loop(own.parent), name="seed-providers")


async def stop() -> None:
    task = _state.pop("task", None)
    if isinstance(task, asyncio.Task):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


# ------------------------------------------------------------------ export
def _own_rules(rules: dict[str, Any]) -> dict[str, Any]:
    """Only what differs from the defaults, without people (they do not exist on another server)."""
    order = [e for e in rules.get("spareOrder") or [] if e.get("key") != "owner"] or sharing_rules.DEFAULTS[
        "spareOrder"
    ]
    return {k: v for k, v in {**rules, "spareOrder": order}.items() if v != sharing_rules.DEFAULTS.get(k)}


async def _shared_out(
    session: AsyncSession, ring: Any, names: dict[str, str]
) -> tuple[list[dict[str, Any]], list[str]]:
    q = (
        select(Account, AccountCredential)
        .join(AccountCredential, AccountCredential.account_id == Account.id)
        .where(Account.shared_all.is_(True), Account.status.not_in(("disconnected", "removed")))
        .order_by(Account.label)
    )
    out, notes, files = [], [], set()
    for a, cred in (await session.execute(q)).all():
        d = await definitions.active(session, a.provider_id)
        if d is None or d.login != "api_key":
            notes.append(f"{a.label}: a shared sign-in; sign in again on the new server")
            continue
        payload = ring.open_json(cred.ciphertext, cred.key_id)
        given = {**(payload.get("params") or {}), **({"model": payload["endpoint"]} if payload.get("endpoint") else {})}
        plain = {f.name for f in d.form if f.kind not in SECRET_KINDS}
        if ({f.name for f in d.form if f.kind in SECRET_KINDS} & set(given)) - {_secret_field(d)}:
            notes.append(f"{a.label}: needs more than one secret; add it in the admin site of the new server")
            continue
        file, n = f"{d.id}.key", 2
        while file in files:
            file, n = f"{d.id}-{n}.key", n + 1
        files.add(file)
        entry: dict[str, Any] = {"provider": d.id, "name": a.label, "keyFile": file}
        if a.weekly_budget_usd is not None:
            entry["weeklyBudgetUsd"] = a.weekly_budget_usd
        caps = {names.get(g, g): p for g, p in (a.shared_caps or {}).items() if g == shared.EVERY or g in names}
        if caps:
            entry["groupCaps"] = caps
        if fields := {k: v for k, v in given.items() if k in plain}:
            entry["fields"] = fields
        if not d.needs_weekly_budget:
            entry["termsConfirmed"] = True
        out.append(entry)
    return out, notes


async def export() -> str:
    """This server's settings as a `seed.yaml`: no people, accounts, keys or usage."""
    deps = accounts_service.get()
    async with deps.sessions() as session:
        groups = list(
            (await session.execute(select(Group).where(Group.deleted_at.is_(None)).order_by(Group.name))).scalars()
        )
        rows = {r.group_id: r for r in (await session.execute(select(GroupSharingRules))).scalars()}
        short = await route_settings.load(session, route_settings.SHORT_NAMES)
        models = await route_settings.load(session, route_settings.MODEL_KEY)
        providers, notes = await _shared_out(session, deps.ring, {g.id: g.name for g in groups})
        data: dict[str, Any] = {"version": 1, "inviteLinkMaxDays": await links.get_max_days(session)}
    data["groups"] = [
        {"name": g.name, **({"rules": r} if (r := _own_rules(sharing_rules.effective(rows.get(g.id)))) else {})}
        for g in groups
    ]
    renamed = {"timeout": "timeout", "stream_timeout": "streamTimeout"}
    data["models"] = {
        "shortNames": dict(sorted(short.items())),
        "timeouts": {
            m: {renamed[k]: v for k, v in route_settings.timeouts(t).items()} for m, t in sorted(models.items())
        },
    }
    data["sharedProviders"] = providers
    head = [
        "# KeyConnect settings, written by `jobs settings-export`. Put it next to the new server's setup as seed.yaml."
    ]
    if providers:
        head.append("# Put each shared provider's API key into the file named by keyFile, in the same folder.")
    head += [f"# Not in this file: {n}" for n in notes]
    return "\n".join(head) + "\n" + yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
