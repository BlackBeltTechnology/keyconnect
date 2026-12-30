"""Plugin People page APIs (admin-plugin "People page", "People drawer manages membership and roles", "Add people from
the plugin", "Temporary passwords are guarded"; tasks 6.15, 8.7, 8.10).

Membership changes are membership-service calls with source "LiteLLM plugin". "Add people" and "Set a temporary
password" are the only Keycloak admin writes (`plugin.kc_users`, kc-sessions); both need a gate sign-in younger than
15 minutes, are refused for realm admins (theirs is reset on the server) and email the person when mail is set up.
"""

import importlib
import logging
import re
from datetime import UTC, datetime
from types import ModuleType
from typing import Literal

import httpx
from fastapi import APIRouter
from keyconnect_plugin.events import AppEventType
from pydantic import Field
from sqlalchemy import func, select

from ... import audit
from ...db.models import Account, ApiKey, Gift, Group, Membership, Role, User
from ...errors import Code, KeyConnectError, unavailable
from ...identity import service as identity_service
from ...identity import store, tenancy
from ...litellm_admin import keys as api_keys
from ...litellm_admin.client import LiteLLMError
from ...plugin import auth as pauth
from ...plugin import kc_users
from ...security import devices, runtime
from ...security.oidc import KeycloakUnavailable
from ..common import StrictBody
from .accounts import LISTED, _commit_and_mirror, set_paused
from .groups import SOURCE, actor

router = APIRouter()
log = logging.getLogger("keyconnect.plugin")
FRESH_S = 15 * 60
ROLES = {"admin": store.ADMIN, "group-admin": store.GROUP_ADMIN}
ROLE_NAMES = {v: k for k, v in ROLES.items()}


def _mail() -> ModuleType:
    """Stream A's install mail (`keyconnect_api.mail`), looked up at call time."""
    return importlib.import_module("keyconnect_api.mail")


def _not_found(what: str = "Person") -> KeyConnectError:
    return KeyConnectError(404, Code.NOT_FOUND, f"{what} not found")


async def _fresh(who: pauth.PluginAdmin) -> None:
    """A gate sign-in younger than 15 minutes, else 401 with the address that signs in again (max_age 0)."""
    now = await runtime.get().now()
    if who.auth_time is None or now - who.auth_time > FRESH_S:
        raise KeyConnectError(
            401,
            Code.UNAUTHENTICATED,
            "Sign in again to set a password",
            extra={"sign_in_url": "/api/web/auth/gate/login?fresh=1&rd=%2Fui%2F"},
        )


# ---------------------------------------------------------------- list and drawer
async def _group_names(session) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return dict((await session.execute(select(Group.id, Group.name).where(Group.deleted_at.is_(None)))).all())


def _person(u: User, ms: list[Membership], roles: list[str], names: dict[str, str]) -> dict:
    home = next((m.group_id for m in ms if m.kind == "home"), None)
    return {
        "id": u.id,
        "name": u.display_name,
        "email": u.email or "",
        "email_verified": u.email_verified,
        "home": {"id": home, "name": names.get(home, "")} if home else None,
        "ask_only": sorted(
            ({"id": m.group_id, "name": names.get(m.group_id, "")} for m in ms if m.kind == "ask_only"),
            key=lambda g: g["name"],
        ),
        "roles": sorted(ROLE_NAMES[r] for r in roles if r in ROLE_NAMES),
        "can_reset_sign_in": store.ADMIN not in roles,  # temporary password, remove passkeys (theirs: on the server)
        "status": u.status,
    }


@router.get("/people")
async def list_people(who: pauth.Admin) -> list[dict]:
    """Every KeyConnect member (a home or ask-only group) and every realm admin, also one without a group yet (the
    first admin of a seeded server); other signed-up people without a group are not listed."""
    async with runtime.get().db() as session:
        names = await _group_names(session)
        ms: dict[str, list[Membership]] = {}
        for m in (await session.execute(select(Membership))).scalars():
            ms.setdefault(m.user_id, []).append(m)
        roles: dict[str, list[str]] = {}
        for uid, role in (await session.execute(select(Role.user_id, Role.role))).all():
            roles.setdefault(uid, []).append(role)
        keys = dict(
            (
                await session.execute(
                    select(ApiKey.user_id, func.count()).where(ApiKey.status != "revoked").group_by(ApiKey.user_id)
                )
            ).all()
        )
        accts = dict(
            (
                await session.execute(
                    select(Account.owner_id, func.count())
                    .where(Account.status.not_in(LISTED), Account.owner_id.is_not(None))
                    .group_by(Account.owner_id)
                )
            ).all()
        )
        listed = {*ms, *(uid for uid, rs in roles.items() if store.ADMIN in rs)}
        users = (await session.execute(select(User).where(User.id.in_(listed)).order_by(User.display_name))).scalars()
        return [
            {
                **_person(u, ms.get(u.id, []), roles.get(u.id, []), names),
                "keys": keys.get(u.id, 0),
                "accounts": accts.get(u.id, 0),
            }
            for u in users
        ]


@router.get("/people/{user_id}")
async def person(user_id: str, who: pauth.Admin) -> dict:
    async with runtime.get().db() as session:
        u = await session.get(User, user_id)
        if u is None:
            raise _not_found()
        names = await _group_names(session)
        ms = list((await session.execute(select(Membership).where(Membership.user_id == user_id))).scalars())
        roles = list((await session.execute(select(Role.role).where(Role.user_id == user_id))).scalars())
        keys = (
            await session.execute(
                select(ApiKey).where(ApiKey.user_id == user_id, ApiKey.status != "revoked").order_by(ApiKey.created_at)
            )
        ).scalars()
        accounts = (
            await session.execute(
                select(Account).where(Account.owner_id == user_id, Account.status.not_in(LISTED)).order_by(Account.id)
            )
        ).scalars()
        gifts = (
            await session.execute(
                select(Gift, Account.label)
                .join(Account, Account.id == Gift.account_id)
                .where((Gift.giver_id == user_id) | (Gift.receiver_id == user_id), Gift.status != "ended")
            )
        ).all()
        others = {g.receiver_id if g.giver_id == user_id else g.giver_id for g, _ in gifts}
        other_names = dict((await session.execute(select(User.id, User.display_name).where(User.id.in_(others)))).all())
        return {
            **_person(u, ms, roles, names),
            "keys": [
                {
                    "id": str(k.id),
                    "name": k.name,
                    "prefix": k.prefix,
                    "status": k.status,
                    "last_used_at": k.last_used_at.isoformat() if k.last_used_at else None,
                }
                for k in keys
            ],
            "accounts": [
                {"id": str(a.id), "label": a.label, "provider": a.provider_id, "status": a.status} for a in accounts
            ],
            "gifts": [
                {
                    "id": str(g.id),
                    "direction": "gives" if g.giver_id == user_id else "gets",
                    "other": other_names.get(g.receiver_id if g.giver_id == user_id else g.giver_id, ""),
                    "account": label,
                    "amount": str(g.amount.normalize()),
                    "unit": g.unit,
                }
                for g, label in gifts
            ],
        }


# ---------------------------------------------------------------- membership and roles
@router.get("/people/{user_id}/impact")
async def home_impact(user_id: str, home: str, who: pauth.Admin) -> dict:
    """What a home group change does, for the confirmation (scenario "Move confirmed")."""
    async with runtime.get().db() as session:
        g = await session.get(Group, home)
        if g is None or g.deleted_at is not None:
            raise _not_found("Group")
        gifts = await session.scalar(
            select(func.count())
            .select_from(Gift)
            .where((Gift.giver_id == user_id) | (Gift.receiver_id == user_id), Gift.status != "ended")
        )
        keys = await session.scalar(
            select(func.count()).select_from(ApiKey).where(ApiKey.user_id == user_id, ApiKey.status != "revoked")
        )
        labels = list(
            (
                await session.execute(
                    select(Account.label).where(Account.owner_id == user_id, Account.status.not_in(LISTED))
                )
            ).scalars()
        )
    return {"gifts": gifts or 0, "keys": keys or 0, "accounts": labels, "group": g.name}


class HomeBody(StrictBody):
    group_id: str | None


class GroupBody(StrictBody):
    group_id: str


class RoleBody(StrictBody):
    role: Literal["admin", "group-admin"]


async def _known(user_id: str) -> None:
    async with runtime.get().db() as session:
        if await session.get(User, user_id) is None:
            raise _not_found()


@router.put("/people/{user_id}/home")
async def set_home(user_id: str, body: HomeBody, who: pauth.Writer) -> dict:
    await identity_service.membership().set_home(actor(who), user_id, body.group_id)
    return {"ok": True}


@router.post("/people/{user_id}/ask")
async def add_ask(user_id: str, body: GroupBody, who: pauth.Writer) -> dict:
    await identity_service.membership().add_ask_only(actor(who), user_id, body.group_id)
    return {"ok": True}


@router.delete("/people/{user_id}/ask/{group_id}")
async def remove_ask(user_id: str, group_id: str, who: pauth.Writer) -> dict:
    await _known(user_id)
    await identity_service.membership().remove_ask_only(actor(who), user_id, group_id)
    return {"ok": True}


@router.post("/people/{user_id}/roles")
async def grant_role(user_id: str, body: RoleBody, who: pauth.Writer) -> dict:
    await identity_service.membership().grant(actor(who), user_id, ROLES[body.role])
    return {"ok": True}


@router.delete("/people/{user_id}/roles/{role}")
async def remove_role(user_id: str, role: Literal["admin", "group-admin"], who: pauth.Writer) -> dict:
    await _known(user_id)
    await identity_service.membership().remove_role(actor(who), user_id, ROLES[role])
    return {"ok": True}


@router.post("/people/{user_id}/suspend")
async def suspend(user_id: str, who: pauth.Writer) -> dict:
    await identity_service.membership().suspend(actor(who), user_id)
    return {"ok": True}


@router.post("/people/{user_id}/restore")
async def restore(user_id: str, who: pauth.Writer) -> dict:
    await identity_service.membership().restore(actor(who), user_id)
    return {"ok": True}


# ---------------------------------------------------------------- security actions (stolen laptop, leaver)
@router.post("/people/{user_id}/revoke-keys")
async def revoke_keys(user_id: str, who: pauth.Writer) -> dict:
    """Scenario "Stolen laptop": identity's revoke path for every key (block + cache bust on every replica, delete in
    the background), the owner notified, one audit row."""
    sync = identity_service.get()
    try:
        async with sync.lock, sync.sessions() as s:
            if await s.get(User, user_id) is None:
                raise _not_found()
            hashes = await api_keys.revoke_user(s, sync.ll, sync.redis, user_id)
            audit.record(
                s,
                actor=who.user_id,
                action="keys.revoke_all",
                source=SOURCE,
                object_type="user",
                object_id=user_id,
                after={"revoked": len(hashes)},
            )
            if hashes:
                text = "An admin revoked your API keys."
                await tenancy.notify(s, user_id, AppEventType.KEY_REVOKED, {"count": len(hashes), "text": text})
            await s.commit()
    except (LiteLLMError, httpx.HTTPError) as e:
        log.warning("revoke all keys of %s failed: %s", user_id, e)
        raise unavailable("LiteLLM did not take the change. Try again.") from None
    for h in hashes:
        sync.purge(h)
    return {"revoked": len(hashes)}


@router.post("/people/{user_id}/pause-accounts")
async def pause_accounts(user_id: str, who: pauth.Writer) -> dict:
    """Admin pause of every account the person owns (same as pausing each, admin-plugin "People page")."""
    try:
        async with runtime.get().db() as session:
            q = select(Account).where(Account.owner_id == user_id, Account.status.not_in(LISTED)).with_for_update()
            n = 0
            for a in list((await session.execute(q)).scalars()):
                n += int(await set_paused(session, a, True, who.user_id))
            await _commit_and_mirror(session)
    except LiteLLMError:
        raise unavailable("LiteLLM did not take the change, nothing was paused. Try again.") from None
    return {"paused": n}


# ---------------------------------------------------------------- add people, temporary passwords (D21)
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]+$")


class NewPerson(StrictBody):
    name: str = Field(max_length=255)
    email: str = Field(max_length=320)
    home_group_id: str
    group_admin: bool = False


async def _notify_mail(to: str, subject: str, body: str) -> bool:
    try:
        mail = _mail()
    except ImportError:  # an install without the mail module: nothing is sent, the admin passes the password on
        log.warning("no mail module: the notice to a person was not sent")
        return False
    s = runtime.get().settings
    if not mail.configured(s):
        return False
    try:
        return bool(await mail.send(s, to, subject, body))
    except Exception as e:  # the person is added either way; the admin sees "mailed: false"
        log.warning("mail to a new person failed: %s", type(e).__name__)
        return False


@router.post("/people")
async def add_person(body: NewPerson, who: pauth.Writer) -> dict:
    """ "Add people": one person with a temporary password shown once (admin-plugin "Add people from the plugin")."""
    await _fresh(who)
    rt = runtime.get()
    email, name = body.email.strip(), " ".join(body.name.split())
    if not name:
        raise KeyConnectError(422, Code.BAD_REQUEST, "Enter a name")
    if not EMAIL.match(email):
        raise KeyConnectError(422, Code.BAD_REQUEST, "Enter an email like name@company.com")
    async with rt.db() as session:
        g = await session.get(Group, body.home_group_id)
        if g is None or g.deleted_at is not None:
            raise _not_found("Group")
        taken = await session.scalar(select(User.id).where(func.lower(User.email) == email.lower()))
    if taken:
        raise KeyConnectError(409, Code.CONFLICT, "Someone with this email is already in KeyConnect.")
    exists = "This person already has an account. Send them an invite link instead."
    password = kc_users.temporary_password()
    try:
        if await kc_users.find_by_email(rt, email):
            raise KeyConnectError(409, Code.CONFLICT, exists)
        user_id = await kc_users.create_user(rt, email=email, name=name, password=password)
    except LookupError:
        raise KeyConnectError(409, Code.CONFLICT, exists) from None
    except KeycloakUnavailable:
        raise unavailable("The sign-in server did not answer. Try again.") from None
    await identity_service.membership().add_person(
        actor(who), user_id, email=email, name=name, home=body.home_group_id, group_admin=body.group_admin
    )
    mailed = await _notify_mail(
        email,
        "Your KeyConnect account",
        f"An admin added you to KeyConnect in {g.name}. Sign in at {rt.settings.origin} with this email and the "
        "temporary password your admin gives you; you choose your own password then.",
    )
    return {"user_id": user_id, "temporary_password": password, "mailed": mailed}


@router.post("/people/{user_id}/temporary-password")
async def temporary_password(user_id: str, who: pauth.Writer) -> dict:
    """Scenario "Lost temporary password": a new one shown once; never for a realm admin."""
    await _fresh(who)
    rt = runtime.get()
    async with rt.db() as session:
        u = await session.get(User, user_id)
        if u is None:
            raise _not_found()
        if await session.get(Role, (user_id, store.ADMIN)) is not None:
            raise KeyConnectError(
                403, Code.FORBIDDEN, "An admin's password is reset on the server (see the deploy guide)"
            )
    password = kc_users.temporary_password()
    try:
        await kc_users.set_temporary_password(rt, user_id, password)
    except KeycloakUnavailable:
        raise unavailable("The sign-in server did not answer. Try again.") from None
    async with rt.db() as session:
        audit.record(
            session,
            actor=who.user_id,
            action="user.temporary_password",
            source=SOURCE,
            object_type="user",
            object_id=user_id,
            group_id=await store.home_group(session, user_id),
            after={"temporary": True},
        )
        await session.commit()
    mailed = False
    if u.email and u.email_verified:
        mailed = await _notify_mail(
            u.email,
            "An admin set a new password for your KeyConnect account",
            "An admin set a temporary password for your KeyConnect account. Ask them for it; you choose your own "
            "password at the next sign-in. If you did not expect this, tell your admin.",
        )
    return {"temporary_password": password, "mailed": mailed, "at": datetime.now(UTC).isoformat()}


@router.post("/people/{user_id}/remove-passkeys")
async def remove_passkeys(user_id: str, who: pauth.Writer) -> dict:
    """Scenario "Lost device": every passkey and authenticator app goes, every browser and desktop app is signed out;
    never for a realm admin. Safe to repeat after a 503."""
    await _fresh(who)
    rt = runtime.get()
    async with rt.db() as session:
        u = await session.get(User, user_id)
        if u is None:
            raise _not_found()
        if await session.get(Role, (user_id, store.ADMIN)) is not None:
            raise KeyConnectError(
                403, Code.FORBIDDEN, "An admin's passkeys are removed on the server (see the deploy guide)"
            )
    try:
        await kc_users.remove_second_checks(rt, user_id)
        await kc_users.sign_out(rt, user_id)
        await devices.end_user(rt, user_id)
    except KeycloakUnavailable:
        raise unavailable("The sign-in server did not answer, so not everything is removed. Try again.") from None
    async with rt.db() as session:
        audit.record(
            session,
            actor=who.user_id,
            action="user.passkeys_removed",
            source=SOURCE,
            object_type="user",
            object_id=user_id,
            group_id=await store.home_group(session, user_id),
            after={"signed_out": True},
        )
        await session.commit()
    mailed = False
    if u.email and u.email_verified:
        mailed = await _notify_mail(
            u.email,
            "An admin removed the passkeys of your KeyConnect account",
            "An admin removed every passkey of your KeyConnect account and signed you out everywhere. Sign in with "
            "your password; you can add a new passkey then. If you did not expect this, tell your admin.",
        )
    return {"ok": True, "mailed": mailed}
