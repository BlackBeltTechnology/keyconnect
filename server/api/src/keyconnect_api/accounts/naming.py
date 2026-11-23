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
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..db.models import Account, User
from ..errors import Code, KeyConnectError
from ..litellm_admin.client import LiteLLMError
from . import deployments, refresh, store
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


async def lock_owner(session: AsyncSession, owner_id: str) -> None:
    await session.execute(select(User.id).where(User.id == owner_id).with_for_update())


async def _labels(session: AsyncSession, owner_id: str, exclude: uuid.UUID | None = None) -> list[str]:
    q = select(Account.label).where(Account.owner_id == owner_id, Account.status != "disconnected")
    if exclude is not None:
        q = q.where(Account.id != exclude)
    return list((await session.execute(q)).scalars())


async def taken(session: AsyncSession, owner_id: str, name: str, exclude: uuid.UUID | None = None) -> str | None:
    """The owner's existing label equal to `name` without regard to case, if any."""
    q = select(Account.label).where(
        Account.owner_id == owner_id, Account.status != "disconnected", func.lower(Account.label) == name.lower()
    )
    if exclude is not None:
        q = q.where(Account.id != exclude)
    return (await session.execute(q.limit(1))).scalar_one_or_none()


async def free(session: AsyncSession, owner_id: str, base: str) -> str:
    """`base` when free, else `base 2`, `base 3`, ... (the first free number)."""
    base = base.strip()[:MAX_LEN].rstrip()
    have = {x.lower() for x in await _labels(session, owner_id)}
    if base.lower() not in have:
        return base
    n = 2
    while numbered(base, n).lower() in have:
        n += 1
    return numbered(base, n)


async def check_free(session: AsyncSession, owner_id: str, name: str, exclude: uuid.UUID | None = None) -> None:
    if (other := await taken(session, owner_id, name, exclude)) is not None:
        raise _bad(f"You already have an account named '{other}'.", 409, Code.CONFLICT)


async def rename(deps: Deps, user_id: str, account_id: uuid.UUID, raw: str) -> Account:
    """Owner only (404 otherwise); `kc_label` follows on the deployment (a failed write is display only, the next
    rename or connect writes it again); `account.changed` to the owner and the group."""
    name = clean(raw)
    async with deps.sessions() as session, session.begin():
        await lock_owner(session, user_id)
        a = await store.load(session, account_id, lock=True)
        if a is None or a.owner_id != user_id or a.status == "disconnected":
            raise _bad("Account not found", 404, Code.NOT_FOUND)
        await check_free(session, user_id, name, exclude=a.id)
        if a.label == name:
            return a
        before, a.label = a.label, name
        audit.record(
            session,
            actor=user_id,
            action="account.rename",
            source="app",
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
