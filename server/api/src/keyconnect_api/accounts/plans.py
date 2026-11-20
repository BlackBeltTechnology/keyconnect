"""Plan and monthly fee from the provider login (subscription-accounts "Plan fee from the detected plan").

No fee is asked at connect. The login says the plan (`plans.detect` of the definition: a token claim or one call
with the access token), `plans.names` names it ("Ultra") and `plans.pricesUsd` prices it. An unknown plan, or a
plan with several prices, leaves the fee unknown (KPI "Value this month" without "for $X fee"). The owner may set
the fee later (`fee_by_owner`); detection never overwrites it, clearing it returns to the detected price.

`plan_name`: None = not read yet (accounts connected before detection, picked up by `backfill_due`), "" = read,
unknown. Backfill keeps a fee the owner typed and drops the one the desktop prefilled from the retired
`defaultFeeUsd` (`LEGACY_DEFAULT_FEES`): staging showed "for $20.00 fee" on a Max account that way.
"""

import logging
import uuid
from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from .. import audit
from ..db.models import Account
from ..errors import Code, KeyConnectError
from . import credentials, definitions, store
from .definitions import Definition
from .service import Deps

log = logging.getLogger("keyconnect.accounts")

MAX_FEE = Decimal(100_000)
BACKFILL_PER_TICK = 20
# the retired `defaultFeeUsd` the connect sheet prefilled (provider definitions before plan detection)
LEGACY_DEFAULT_FEES = {
    "claude": Decimal(20),
    "chatgpt": Decimal(20),
    "gemini": Decimal(20),
    "copilot": Decimal(10),
    "kimi": Decimal(19),
    "zai_glm": Decimal(15),
}
BAD_FEE = "Enter a plan fee from $0 to $100,000 with at most 2 decimals, or leave it empty."


def price_of(d: Definition | None, plan_name: str | None) -> Decimal | None:
    if d is None or d.plans is None or not plan_name:
        return None
    p = d.plans.prices_usd.get(plan_name)
    return None if p is None else Decimal(str(p))


def resolve(d: Definition, raw: str | None) -> tuple[str, Decimal | None]:
    """(plan name or "", price or None) of a raw provider value."""
    if d.plans is None or raw is None:
        return "", None
    name = d.plans.names.get(raw, "")
    return name, price_of(d, name)


async def detect(deps: Deps, d: Definition, access: str, id_token: str | None = None) -> tuple[str, Decimal | None]:
    if d.plans is None:
        return "", None
    return resolve(d, await deps.provider.plan(d, access, id_token))


def apply(a: Account, name: str, price: Decimal | None) -> None:
    a.plan_name = name
    if not a.fee_by_owner:
        a.subscription_fee_usd = price


def check_fee(fee: Decimal | None) -> Decimal | None:
    if fee is None:
        return None
    try:
        if not Decimal(0) <= fee <= MAX_FEE or fee != fee.quantize(Decimal("0.01")):
            raise KeyConnectError(400, Code.BAD_REQUEST, BAD_FEE)
    except InvalidOperation as e:
        raise KeyConnectError(400, Code.BAD_REQUEST, BAD_FEE) from e
    return fee


async def set_fee(deps: Deps, user_id: str, account_id: uuid.UUID, fee: Decimal | None) -> Account:
    """Owner only. A number is the owner's fee; None returns to the detected plan's price (or unknown)."""
    fee = check_fee(fee)
    async with deps.sessions() as session, session.begin():
        a = await store.load(session, account_id, lock=True)
        if a is None or a.owner_id != user_id or a.status == "disconnected":
            raise KeyConnectError(404, Code.NOT_FOUND, "Account not found")
        before = a.subscription_fee_usd
        if fee is None:
            a.fee_by_owner = False
            a.subscription_fee_usd = price_of(await definitions.active(session, a.provider_id), a.plan_name)
        else:
            a.fee_by_owner, a.subscription_fee_usd = True, fee
        audit.record(
            session,
            actor=user_id,
            action="account.fee",
            source="app",
            object_type="account",
            object_id=str(a.id),
            group_id=a.group_id,
            before={"fee_usd": None if before is None else str(before)},
            after={"fee_usd": None if a.subscription_fee_usd is None else str(a.subscription_fee_usd)},
        )
    return a


async def backfill_due(deps: Deps) -> int:
    """Accounts whose plan was never read: read it once (active accounts with a usable token; others wait)."""
    async with deps.sessions() as session:
        q = (
            select(Account.id, Account.provider_id)
            .where(Account.plan_name.is_(None), Account.status != "disconnected")
            .order_by(Account.connected_at)
            .limit(BACKFILL_PER_TICK)
        )
        rows = (await session.execute(q)).all()
        defs = {pid: await definitions.active(session, pid) for pid in {p for _, p in rows}}
    done = 0
    for aid, pid in rows:
        d = defs[pid]
        name, price = "", None
        if d is not None and d.plans is not None:
            cred = await credentials.credential_for(aid, deps)
            if cred is None:
                continue  # not active or token expired: the next tick after a refresh
            name, price = await detect(deps, d, cred.api_key)
        async with deps.sessions() as session, session.begin():
            a = await store.load(session, aid, lock=True)
            if a is None or a.plan_name is not None:
                continue
            legacy = LEGACY_DEFAULT_FEES.get(a.provider_id)
            if a.subscription_fee_usd is not None and a.subscription_fee_usd != legacy:
                a.fee_by_owner = True  # typed by the owner, not the prefilled default
            apply(a, name, price)
            done += 1
    return done
