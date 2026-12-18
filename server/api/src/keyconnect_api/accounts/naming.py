"""Account names (subscription-accounts "Account names"). `accounts.label` is the name shown everywhere: own
cards, the queue, asks and gifts, notifications, the web client, KPIs and `model_info.kc_label`.

Rules: trimmed, 1 to 40 characters, no control or invisible formatting characters (bidi overrides, zero-width
spaces; the emoji joiner stays allowed), unique per owner without regard to case among accounts not
disconnected. A new account gets the chosen name, else the provider name, numbered from 2 when taken
("Claude", "Claude 2"): never the provider email, which other group members would see. One owner's naming
writes are serialized on the user row.
"""

import logging
import unicodedata
import uuid
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Account, Group, User
from ..errors import Code, KeyConnectError
from ..litellm_admin.client import LiteLLMError
from . import deployments, refresh, scope, store
from .definitions import Definition
from .service import Deps

log = logging.getLogger("keyconnect.accounts")

MAX_LEN = 40
_BAD = {"Cc", "Cf", "Cs", "Zl", "Zp"}
_ZWJ = "\u200d"  # emoji sequences
# Where the provider keeps the browser session that a second login would reuse (same-identity hint). A login
# with an account chooser (`prompt=select_account`, Google) never reuses it silently: no site.
SIGN_IN_SITE = {"claude": "claude.ai", "chatgpt": "chatgpt.com"}


def _bad(message: str, status: int = 400, code: Code = Code.BAD_REQUEST) -> KeyConnectError:
    return KeyConnectError(status, code, message)


def clean(raw: str) -> str:
    name = raw.strip()
    if not 1 <= len(name) <= MAX_LEN:
        raise _bad(f"Enter a name of 1 to {MAX_LEN} characters.")
    if any(unicodedata.category(c) in _BAD and c != _ZWJ for c in name):
        raise _bad("Names can't contain control characters.")
    return name


def numbered(base: str, n: int) -> str:
    suffix = f" {n}"
    return base[: MAX_LEN - len(suffix)].rstrip() + suffix


def shown(label: str, provider_name: str) -> str:
    """The name in sentences for other people: "Claude 2" as is, a chosen name with its provider ("'Work' (Claude)")."""
    lo, p = label.casefold(), provider_name.casefold()
    return label if lo == p or lo.startswith(p + " ") else f"'{label}' ({provider_name})"


def _chooser(d: Definition) -> bool:
    return d.oauth is not None and "select_account" in str(d.oauth.extra_authorize.get("prompt", "")).split()


def sign_in_site(d: Definition) -> str | None:
    if d.login == "api_key" or _chooser(d):
        return None
    if d.id in SIGN_IN_SITE:
        return SIGN_IN_SITE[d.id]
    url = d.oauth.authorize_url if d.oauth else d.device.device_code_url if d.device else ""
    return urlsplit(url).hostname or None


def same_identity(d: Definition, label: str, who: str | None = None) -> str:
    """Answer when the owner connects an account they already have (another user's stays generic); `who` is the
    email (or login) the provider returned for this login, shown to its owner so they see which account it was."""
    if d.login == "api_key":
        return f"This key is already connected as '{label}'."
    this = f"This {d.name} account ({who})" if who else f"This {d.name} account"
    if _chooser(d):
        return (
            f"{this} is already connected as '{label}'. To add another one, choose a different "
            "account when you sign in."
        )
    return (
        f"{this} is already connected as '{label}'. To add another one, sign out of "
        f"{sign_in_site(d)} in your browser first, or use another browser profile."
    )


async def lock_owner(session: AsyncSession, owner_id: str | None, group_id: str | None = None) -> None:
    """Serialize naming per owner, or per group for its group accounts (owner None)."""
    if owner_id is None:
        await session.execute(select(Group.id).where(Group.id == group_id).with_for_update())
        return
    await session.execute(select(User.id).where(User.id == owner_id).with_for_update())


def _named_by(owner_id: str | None, group_id: str | None) -> Any:
    """Names are unique per owner; a group's group accounts (owner None) share one name space."""
    if owner_id is None:
        return Account.owner_id.is_(None) & (Account.group_id == group_id)
    return Account.owner_id == owner_id


async def _labels(
    session: AsyncSession, owner_id: str | None, exclude: uuid.UUID | None = None, group_id: str | None = None
) -> list[str]:
    q = select(Account.label).where(_named_by(owner_id, group_id), Account.status != "disconnected")
    if exclude is not None:
        q = q.where(Account.id != exclude)
    return list((await session.execute(q)).scalars())


async def taken(
    session: AsyncSession,
    owner_id: str | None,
    name: str,
    exclude: uuid.UUID | None = None,
    group_id: str | None = None,
) -> str | None:
    """The owner's (or the group's, for group accounts) existing label equal to `name` regardless of case, if any."""
    q = select(Account.label).where(
        _named_by(owner_id, group_id), Account.status != "disconnected", func.lower(Account.label) == name.lower()
    )
    if exclude is not None:
        q = q.where(Account.id != exclude)
    return (await session.execute(q.limit(1))).scalar_one_or_none()


async def free(session: AsyncSession, owner_id: str | None, base: str, group_id: str | None = None) -> str:
    """`base` when free, else `base 2`, `base 3`, ... (the first free number)."""
    base = base.strip()[:MAX_LEN].rstrip()
    have = {x.lower() for x in await _labels(session, owner_id, group_id=group_id)}
    if base.lower() not in have:
        return base
    n = 2
    while numbered(base, n).lower() in have:
        n += 1
    return numbered(base, n)


async def check_free(
    session: AsyncSession,
    owner_id: str | None,
    name: str,
    exclude: uuid.UUID | None = None,
    group_id: str | None = None,
) -> None:
    if (other := await taken(session, owner_id, name, exclude, group_id)) is not None:
        raise _bad(f"You already have an account named '{other}'.", 409, Code.CONFLICT)


async def rename(deps: Deps, user_id: "str | scope.Actor", account_id: uuid.UUID, raw: str) -> Account:
    """Owner only (404 otherwise), or a group account's admins (403 otherwise, `scope.check_account`); `kc_label`
    follows on the deployment (a failed write is display only, the next rename or connect writes it again);
    `account.changed` to the owner and the group."""
    name = clean(raw)
    who = scope.actor(user_id)
    user_id = who.user_id
    async with deps.sessions() as session, session.begin():
        peek = scope.check_account(who, await store.load(session, account_id))
        await lock_owner(session, peek.owner_id, peek.group_id)
        a = scope.check_account(who, await store.load(session, account_id, lock=True))
        await check_free(session, a.owner_id, name, exclude=a.id, group_id=a.group_id)
        if a.label == name:
            return a
        before, a.label = a.label, name
        audit.record(
            session,
            actor=user_id,
            action="account.rename",
            source=who.source,
            object_type="account",
            object_id=str(a.id),
            group_id=a.group_id,
            before={"label": before},
            after={"label": name},
        )
        if a.deployment_id:
            try:
                body = deployments.state_body(a.deployment_id, {"kc_label": name})
                await deployments.update(session, deps.litellm, a.deployment_id, body)
            except (LiteLLMError, OSError) as e:
                log.warning("kc_label write failed for %s: %s", a.id, e)
        await refresh.notify_status(session, a)
    return a
