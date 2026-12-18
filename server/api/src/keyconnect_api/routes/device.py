"""Device sign-in for tools (group-admins-and-admin-plugin D23; pi-provider-package "Device sign-in creates a named API
key"): a tool without a browser of its own gets a named API key after its user approves it on `/device`.

Public (rate-limited per address, `DEVICE_PER_MIN`): `POST /api/device/start` -> device code (the tool's secret),
user code `XXXX-XXXX` (typed by the person), `<origin>/device`, 600 s; `POST /api/device/poll` -> `pending`,
`denied`, `expired`, or once `approved` with the key. Browser class (web session, CSRF on every call, the code only
in the body): `/api/web/device/lookup|approve|deny`. Wrong codes count per address (`DEVICE_CODE_FAILS_PER_MIN`, 429
after). Only HMACs of both codes are stored; codes never appear in logs or URLs. The key is issued on the first poll
after the approval through the API access page's key path (`issue_key`, audited `key.create` source `device`), so
no secret is kept between approval and poll and an abandoned sign-in leaves no key.
"""

import hashlib
import hmac
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .. import audit, auth
from ..auth import WebUser, web_csrf
from ..db.models import DeviceGrant
from ..errors import ERROR_RESPONSES, Code, KeyConnectError, unavailable
from ..security import ratelimit, runtime
from ..security.ratelimit import client_ip
from .common import StrictBody
from .web.keys import issue_key

router = APIRouter(tags=["device"], responses=ERROR_RESPONSES)
log = logging.getLogger("keyconnect.device")

TTL_S = 600
INTERVAL_S = 5
DEVICE_PER_MIN = 30  # start + poll per address (a tool polls every 5 s: 12 a minute)
DEVICE_CODE_FAILS_PER_MIN = 10  # wrong user codes per address
ALPHABET = "BCDFGHJKLMNPQRSTVWXZ"  # RFC 8628 6.1: no vowels (no words), no look-alike digits
NOT_FOUND = "This code is not valid. Check the code in your tool, or start the sign-in again there."
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _plain(v: str) -> str:
    if _CONTROL.search(v) or not v.strip():
        raise ValueError("letters, digits and spaces only")
    return v.strip()


Name = Annotated[str, Field(min_length=1, max_length=64), AfterValidator(_plain)]


class DeviceStart(StrictBody):
    client: Annotated[str, Field(min_length=1, max_length=32), AfterValidator(_plain)]  # "pi"
    device: Name  # "work-laptop"


class DeviceStarted(BaseModel):
    device_code: str
    user_code: str  # "WDJB-MJHT"
    verification_uri: str  # "<origin>/device"
    expires_in: int
    interval: int


class DevicePoll(StrictBody):
    device_code: str = Field(min_length=1, max_length=128)


class DevicePolled(BaseModel):
    status: Literal["pending", "denied", "expired", "approved"]
    api_key: str | None = None  # once, with "approved"
    name: str | None = None
    server: str | None = None


class UserCode(StrictBody):
    user_code: str = Field(min_length=1, max_length=32)


class DeviceRequest(BaseModel):
    client: str
    device: str
    name: str  # "<client> on <device>": the key's name
    started_at: str
    ip: str


def _hash(purpose: str, value: str) -> str:
    secret = runtime.get().settings.require("session_secret")
    return hmac.new(secret.encode(), f"device-{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def _normal_code(raw: str) -> str:
    """What the person typed, as stored: letters of the alphabet only, upper case (`wdjb mjht` = `WDJB-MJHT`)."""
    return "".join(c for c in raw.upper() if c in ALPHABET)


def _user_code() -> str:
    code = "".join(secrets.choice(ALPHABET) for _ in range(8))
    return f"{code[:4]}-{code[4:]}"


def _key_name(g: DeviceGrant) -> str:
    return f"{g.client} on {g.device_name}"[:64]


async def _now() -> datetime:
    return datetime.fromtimestamp(await runtime.get().now(), UTC)


@router.post("/api/device/start")
async def start(body: DeviceStart, request: Request) -> DeviceStarted:
    rt = runtime.get()
    await ratelimit.count(rt.redis, await rt.now(), "device", client_ip(request), DEVICE_PER_MIN)
    now = await _now()
    device_code, user_code = secrets.token_urlsafe(32), _user_code()
    try:
        async with rt.db() as db:
            await db.execute(delete(DeviceGrant).where(DeviceGrant.expires_at < now - timedelta(days=1)))
            db.add(
                DeviceGrant(
                    device_code_hash=_hash("grant", device_code),
                    user_code_hash=_hash("code", _normal_code(user_code)),
                    client=body.client,
                    device_name=body.device,
                    ip=client_ip(request)[:64],
                    status="pending",
                    created_at=now,
                    expires_at=now + timedelta(seconds=TTL_S),
                )
            )
            await db.commit()
    except IntegrityError:  # a user code still in the table (1 in 2.5e10): the tool starts again
        raise unavailable() from None
    except SQLAlchemyError:
        raise unavailable() from None
    log.info("device sign-in started for %s", body.client)
    return DeviceStarted(
        device_code=device_code,
        user_code=user_code,
        verification_uri=f"{rt.settings.origin}/device",
        expires_in=TTL_S,
        interval=INTERVAL_S,
    )


@router.post("/api/device/poll", response_model_exclude_none=True)
async def poll(body: DevicePoll, request: Request) -> DevicePolled:
    rt = runtime.get()
    await ratelimit.count(rt.redis, await rt.now(), "device", client_ip(request), DEVICE_PER_MIN)
    now = await _now()
    async with rt.db() as db:
        g = (
            await db.execute(
                select(DeviceGrant).where(DeviceGrant.device_code_hash == _hash("grant", body.device_code))
            )
        ).scalar_one_or_none()
        if g is None or g.status == "used" or (g.status == "pending" and g.expires_at <= now):
            return DevicePolled(status="expired")
        if g.status in ("pending", "denied"):
            return DevicePolled(status=g.status)  # type: ignore[arg-type]
        # approved: hand out one key, once (the row turns `used` before the key exists)
        taken = await db.execute(
            update(DeviceGrant)
            .where(DeviceGrant.id == g.id, DeviceGrant.status == "approved")
            .values(status="used")
            .returning(DeviceGrant.id)
        )
        if taken.first() is None:
            return DevicePolled(status="expired")
        await db.commit()
    try:
        who = await auth.resolve(str(g.user_id), "web", None)
        group_id = who.require_group()
    except KeyConnectError:  # suspended or without a group since the approval
        return DevicePolled(status="denied")
    try:
        secret, name = await _issue(str(g.user_id), group_id, _key_name(g))
    except KeyConnectError as e:
        if e.status != 503:
            return DevicePolled(status="denied")
        async with rt.db() as db:  # the gateway is down: the tool polls again
            await db.execute(update(DeviceGrant).where(DeviceGrant.id == g.id).values(status="approved"))
            await db.commit()
        return DevicePolled(status="pending")
    return DevicePolled(status="approved", api_key=secret, name=name, server=rt.settings.origin)


async def _issue(user_id: str, group_id: str, name: str) -> tuple[str, str]:
    """`issue_key` under the first free name: "pi on work-laptop", then " (2)", " (3)"..."""
    for n in range(1, 10):
        candidate = name if n == 1 else f"{name[:58]} ({n})"
        try:
            secret, key = await issue_key(user_id=user_id, group_id=group_id, name=candidate, source="device")
        except KeyConnectError as e:
            if e.status == 409:
                continue
            raise
        return secret, key.name
    raise KeyConnectError(409, Code.CONFLICT, "Too many keys with this name")


async def _pending(request: Request, raw: str) -> DeviceGrant:
    """The pending, unexpired grant of a typed user code; a wrong code counts toward the address's limit."""
    rt = runtime.get()
    ip, now = client_ip(request), await rt.now()
    await ratelimit.check(rt.redis, now, "devicecode", ip, DEVICE_CODE_FAILS_PER_MIN)
    code = _normal_code(raw)
    async with rt.db() as db:
        g = None
        if len(code) == 8:
            g = (
                await db.execute(select(DeviceGrant).where(DeviceGrant.user_code_hash == _hash("code", code)))
            ).scalar_one_or_none()
    if g is None or g.status != "pending" or g.expires_at <= datetime.fromtimestamp(now, UTC):
        await ratelimit.count(rt.redis, now, "devicecode", ip, DEVICE_CODE_FAILS_PER_MIN)
        raise KeyConnectError(404, Code.NOT_FOUND, NOT_FOUND)
    return g


@router.post("/api/web/device/lookup", dependencies=[Depends(web_csrf)])
async def lookup(body: UserCode, request: Request, who: WebUser) -> DeviceRequest:
    """What the person is about to approve: tool, device, when and from which address the sign-in started."""
    g = await _pending(request, body.user_code)
    return DeviceRequest(
        client=g.client, device=g.device_name, name=_key_name(g), started_at=g.created_at.isoformat(), ip=g.ip
    )


async def _answer(request: Request, raw: str, who: auth.Principal, status: str) -> None:
    g = await _pending(request, raw)
    rt = runtime.get()
    async with rt.db() as db:
        done = await db.execute(
            update(DeviceGrant)
            .where(DeviceGrant.id == g.id, DeviceGrant.status == "pending")
            .values(status=status, user_id=who.user_id)
            .returning(DeviceGrant.id)
        )
        if done.first() is None:
            raise KeyConnectError(404, Code.NOT_FOUND, NOT_FOUND)
        audit.record(
            db,
            actor=who.user_id,
            action=f"device.{'approve' if status == 'approved' else 'deny'}",
            source="web",
            object_type="device_grant",
            object_id=str(g.id),
            group_id=who.group_id,
            after={"name": _key_name(g)},
        )
        await db.commit()


@router.post("/api/web/device/approve", status_code=204, dependencies=[Depends(web_csrf)])
async def approve(body: UserCode, request: Request, who: WebUser) -> Response:
    """403 `keyconnect_group_required` without a home group; 404 for a wrong, used or expired code."""
    who.require_group()
    await ratelimit.hit(runtime.get(), "keys", who.user_id)  # a key per approval: the API access page's limit
    await _answer(request, body.user_code, who, "approved")
    return Response(status_code=204)


@router.post("/api/web/device/deny", status_code=204, dependencies=[Depends(web_csrf)])
async def deny(body: UserCode, request: Request, who: WebUser) -> Response:
    await _answer(request, body.user_code, who, "denied")
    return Response(status_code=204)
