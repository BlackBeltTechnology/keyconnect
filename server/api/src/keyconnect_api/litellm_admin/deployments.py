"""Reconcile of account deployments (litellm-admin: desired state per account, admin disable/delete detection,
foreign deployments). Desired state is the `accounts` row (+ credential expiry); KeyConnect's writes are in
`litellm_write_log` (`model_info.kc_status` is logged per field, see `client.LiteLLM.write`).

- `kc_*` drift is put back (one `/model/update`, audited), except `kc_status` of an admin-disabled account.
- Live `kc_status: paused` that KeyConnect did not write last = admin disable (`admin_disabled`, paused by
  admin); `active` again on an admin-disabled account = admin re-enable.
- Missing deployment after KeyConnect's last successful write = deleted outside KeyConnect: never a disconnect
  (never-sign-users-out D7). Recreated and paused by an admin (`admin_disabled`, audited
  `account.admin_delete_paused`, owner notified); the login stays alive. Last write failed (creation 500) =
  recreated. More than 20 % of KeyConnect's deployments missing at once = restore/crash: all recreated unchanged,
  operator alert.
- Route settings (design D28): the `litellm_params` they own (`timeout`, `stream_timeout`, `extra_headers`) are compared
  with the desired state and drift is put back with one `/model/update` (`deployment.restore_params`, header names
  only). A missing timeout reads as the gateway value; a header value `/model/info` masks is checked by name only.
- Deployments without a KeyConnect account are foreign: `kc_status: disabled` once, audited, alerted (the
  strategy routes only to accounts in redis-kc, so they get no traffic).
A `/model/info` failure raises before any change (caller logs it).
"""

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from keyconnect_plugin.events import AppEventType
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import audit
from ..accounts import definitions, route_settings, scope
from ..accounts import deployments as acc_dep
from ..accounts import store as acc_store
from ..accounts.crypto import KeyRing
from ..db.models import Account, AccountCredential, LitellmWriteLog
from ..identity import tenancy
from .client import LiteLLM, LiteLLMError, value_hash
from .reconcile import _alert, _when, attribute

log = logging.getLogger("keyconnect.litellm_admin")
MASS_SHARE = 0.2  # more than this share missing at once is a restore, not admin deletes ...
MASS_MIN = 2  # ... from this many on (one delete is over 20% on an install with fewer than 5 accounts)
NOT_DEPLOYED = ("disconnected", "removed")
FOREIGN_STATUS = "disabled"
STATUS_FIELD = "model_info.kc_status"


@dataclass
class DeploymentReport:
    restored: list[str] = field(default_factory=list)
    admin_disabled: list[str] = field(default_factory=list)
    admin_enabled: list[str] = field(default_factory=list)
    paused: list[str] = field(default_factory=list)
    recreated: list[str] = field(default_factory=list)
    foreign: list[str] = field(default_factory=list)


def desired_info(a: Account, cred: AccountCredential | None) -> dict[str, Any]:
    assert a.deployment_id
    return acc_dep.model_info(
        dep_id=a.deployment_id,
        account_id=str(a.id),
        owner=a.owner_id,
        group=a.group_id,
        plan=a.plan,
        status=a.status,
        models=list(a.models or []),
        token_expires_ms=acc_store.ms(cred.access_expires_at) if cred else 0,
        paused_by=a.paused_by,
        shared_all=a.shared_all,
    )


async def _last_write(session: AsyncSession, dep_id: str, status_only: bool = False) -> LitellmWriteLog | None:
    q = select(LitellmWriteLog).where(LitellmWriteLog.object_type == "deployment", LitellmWriteLog.object_id == dep_id)
    if status_only:
        q = q.where(LitellmWriteLog.ok.is_(True), LitellmWriteLog.fields.has_key(STATUS_FIELD))
    return (await session.execute(q.order_by(LitellmWriteLog.id.desc()).limit(1))).scalar_one_or_none()


async def _own_pause(session: AsyncSession, dep_id: str) -> bool:
    """Did KeyConnect's last successful `kc_status` write set `paused`?"""
    w = await _last_write(session, dep_id, status_only=True)
    return w is not None and w.fields.get(STATUS_FIELD) == value_hash("paused")


async def _notify_status(session: AsyncSession, a: Account) -> None:
    payload = {"account_id": str(a.id), "status": a.status}
    if a.paused_by:
        payload["paused_by"] = a.paused_by
    for uid in [a.owner_id] if a.owner_id else await scope.admins(session, a.group_id):  # group account: its admins
        await tenancy.notify(session, uid, AppEventType.ACCOUNT_CHANGED, payload)


async def _admin_state(session: AsyncSession, a: Account, live_status: Any, dep: dict[str, Any]) -> str | None:
    """Admin disable / re-enable through `kc_status`; returns the change made, if any."""
    assert a.deployment_id
    if not a.admin_disabled and live_status == "paused" and a.status != "paused":
        if await _own_pause(session, a.deployment_id):
            return None  # KeyConnect's own pause still showing: the restore below puts the row state back
        before = {"status": a.status, "admin_disabled": False}
        a.admin_disabled, a.status, a.paused_by = True, "paused", "admin"
        change = "account.admin_disable"
    elif a.admin_disabled and live_status == "active":
        before = {"status": a.status, "admin_disabled": True}
        a.admin_disabled, a.status, a.paused_by = False, "active", None
        change = "account.admin_enable"
    else:
        return None
    audit.record(
        session,
        actor=await attribute(session, _when(dep.get("model_info") or {})),
        action=change,
        source="litellm",
        object_type="account",
        object_id=str(a.id),
        group_id=a.group_id,
        before=before,
        after={"status": a.status, "admin_disabled": a.admin_disabled},
    )
    await _notify_status(session, a)
    return change


async def _restore(session: AsyncSession, ll: LiteLLM, a: Account, live: dict[str, Any], want: dict[str, Any]) -> bool:
    """Put KeyConnect's `kc_*` values back (never `kc_status` of an admin-disabled account)."""
    assert a.deployment_id
    skip = {"id"} | ({"kc_status", "kc_paused_by"} if a.admin_disabled else set())
    diff = {k: v for k, v in want.items() if k not in skip and live.get(k) != v}
    if not a.admin_disabled and "kc_paused_by" in live and "kc_paused_by" not in want:
        diff["kc_paused_by"] = None
    if not diff:
        return False
    await acc_dep.update(session, ll, a.deployment_id, acc_dep.state_body(a.deployment_id, diff))
    audit.record(
        session,
        actor=await attribute(session, _when(live)) if set(diff) - {"kc_status", "kc_paused_by"} else "keyconnect",
        action="deployment.restore",
        source="reconcile",
        object_type="account",
        object_id=str(a.id),
        group_id=a.group_id,
        before={k: live.get(k) for k in diff},
        after=diff,
    )
    return True


def _masked(v: Any) -> bool:
    return "*" in str(v)


def _params_drift(live: dict[str, Any], want: dict[str, Any]) -> dict[str, Any]:
    diff: dict[str, Any] = {}
    for f in ("timeout", "stream_timeout"):
        if route_settings.effective(live, f) != route_settings.effective(want, f):
            diff[f] = route_settings.effective(want, f)
    lh, wh = live.get("extra_headers") or {}, want.get("extra_headers") or {}
    lower = {k.lower(): v for k, v in lh.items()}
    if {k.lower() for k in lh} != {k.lower() for k in wh} or any(
        lower[k.lower()] != v and not _masked(lower[k.lower()]) for k, v in wh.items()
    ):
        diff["extra_headers"] = wh
    return diff


def _shown(params: dict[str, Any]) -> dict[str, Any]:
    """Audit form: timeouts as they are, headers by name only."""
    out = {k: v for k, v in params.items() if k != "extra_headers"}
    if "extra_headers" in params:
        out["headers"] = sorted(params["extra_headers"] or {}, key=str.lower)
    return out


async def _restore_params(
    session: AsyncSession, ll: LiteLLM, a: Account, dep: dict[str, Any], want: dict[str, Any]
) -> bool:
    assert a.deployment_id
    live = dep.get("litellm_params") or {}
    diff = _params_drift(live, want)
    if not diff:
        return False
    await acc_dep.update(session, ll, a.deployment_id, acc_dep.params_body(a.deployment_id, diff))
    before = {k: live.get(k) for k in diff}
    audit.record(
        session,
        actor=await attribute(session, _when(dep.get("model_info") or {})),
        action="deployment.restore_params",
        source="reconcile",
        object_type="account",
        object_id=str(a.id),
        group_id=a.group_id,
        before=_shown({k: v for k, v in before.items() if v is not None or k == "extra_headers"}),
        after=_shown(diff),
    )
    return True


class _Routes:
    """Route settings and definitions for one pass; header values decrypted only for routes that have headers."""

    def __init__(self, session: AsyncSession, ring: KeyRing | None) -> None:
        self.session, self.ring = session, ring
        self.defs: dict[str, definitions.Definition | None] = {}
        self.stored: dict[str, dict[str, Any]] | None = None

    async def want(self, provider_id: str) -> dict[str, Any] | None:
        if self.stored is None:
            self.stored = await route_settings.load(self.session, route_settings.ROUTE_KEY)
        if provider_id not in self.defs:
            self.defs[provider_id] = await definitions.active(self.session, provider_id)
        d = self.defs[provider_id]
        if d is None:
            return None
        entry = self.stored.get(provider_id)
        if route_settings.header_names(entry) and self.ring is None:
            self.ring = _ring()
        return route_settings.deployment_params(d, entry, self.ring)


async def _pause_missing(session: AsyncSession, a: Account) -> None:
    """Deleted outside KeyConnect (an admin in LiteLLM, or a partial LiteLLM restore): paused by an admin, never
    removed, so the owner keeps the login; only the owner, a group admin or a realm admin disconnects."""
    before = {"status": a.status, "admin_disabled": a.admin_disabled}
    a.admin_disabled, a.status, a.paused_by = True, "paused", "admin"
    audit.record(
        session,
        actor="unknown admin (LiteLLM admin site)",
        action="account.admin_delete_paused",
        source="reconcile",
        object_type="account",
        object_id=str(a.id),
        group_id=a.group_id,
        before=before,
        after={"status": a.status, "admin_disabled": True},
    )
    await _notify_status(session, a)


async def _recreate(session: AsyncSession, ll: LiteLLM, ring: KeyRing, a: Account) -> bool:
    cred = await session.get(AccountCredential, a.id)
    d = await definitions.active(session, a.provider_id)
    if cred is None or d is None or d.exchange is not None or not a.deployment_id:
        # Copilot holds an exchanged token: the next refresh writes it (WP-accounts); nothing to rebuild here
        log.error("deployment %s of account %s cannot be recreated by reconcile", a.deployment_id, a.id)
        return False
    secret = ring.open_json(cred.ciphertext, cred.key_id)
    key = secret.get("access") or secret.get("api_key") or ""
    entry = (await route_settings.load(session, route_settings.ROUTE_KEY)).get(a.provider_id)
    route = route_settings.deployment_params(d, entry, ring)
    body = acc_dep.new_body(d, key, desired_info(a, cred), extra=secret.get("params"), route=route)
    await acc_dep.create(session, ll, a.deployment_id, body)
    return True


async def _foreign(session: AsyncSession, ll: LiteLLM, dep_id: str, dep: dict[str, Any]) -> bool:
    info = dep.get("model_info") or {}
    if info.get("kc_status") == FOREIGN_STATUS:
        return False
    await acc_dep.update(session, ll, dep_id, acc_dep.state_body(dep_id, {"kc_status": FOREIGN_STATUS}))
    audit.record(
        session,
        actor=await attribute(session, _when(info)),
        action="deployment.foreign_disable",
        source="reconcile",
        object_type="deployment",
        object_id=dep_id,
        after={"model_name": dep.get("model_name"), "kc_status": FOREIGN_STATUS},
    )
    await _alert(session, f"foreign_deployment:{dep_id}", {"deployment_id": dep_id, "model": dep.get("model_name")})
    return True


async def reconcile_deployments(session: AsyncSession, ll: LiteLLM, ring: KeyRing | None = None) -> DeploymentReport:
    """One pass over account deployments. Caller commits, then `tenancy.remirror`s the touched accounts."""
    report = DeploymentReport()
    q = select(Account).where(
        Account.deployment_id.is_not(None), Account.status.notin_(NOT_DEPLOYED), Account.admin_removed.is_(False)
    )
    # SKIP LOCKED: an account a request holds right now (Yes, disconnect, refresh) waits for the next pass. A
    # blocking lock on every account deadlocked with a Yes racing a disconnect (CI run 45191315799, X216).
    q = q.order_by(Account.connected_at, Account.id)
    all_ids = {str(d) for d in (await session.execute(q.with_only_columns(Account.deployment_id))).scalars()}
    ours = list((await session.execute(q.with_for_update(skip_locked=True))).scalars())
    # Rows before LiteLLM's list: a connect commits its row after creating the deployment, so a row read here has
    # its deployment in the list below; one committed during the fetch is not seen (and carries kc_account).
    live = {str((d.get("model_info") or {}).get("id")): d for d in await ll.list_models()}
    for busy in all_ids - {a.deployment_id for a in ours}:
        live.pop(busy, None)  # ours, only busy: never counted as foreign or missing
    touched: list[uuid.UUID] = []
    missing: list[Account] = []
    routes = _Routes(session, ring)
    for a in ours:
        assert a.deployment_id
        dep = live.pop(a.deployment_id, None)
        if dep is None:
            missing.append(a)
            continue
        info = dep.get("model_info") or {}
        change = await _admin_state(session, a, info.get("kc_status"), dep)
        if change:
            touched.append(a.id)
            (report.admin_disabled if change == "account.admin_disable" else report.admin_enabled).append(str(a.id))
        cred = await session.get(AccountCredential, a.id)
        want = desired_info(a, cred)
        if cred is not None and not cred.deployment_synced:
            want.pop("kc_token_expires")  # the deployment still holds the old token (WP-accounts retries)
        restored = await _restore(session, ll, a, info, want)
        params = await routes.want(a.provider_id)
        if params is not None and await _restore_params(session, ll, a, dep, params):
            restored = True
        if restored:
            report.restored.append(str(a.id))
    deleted: list[Account] = []
    retry: list[Account] = []
    for a in missing:
        assert a.deployment_id
        w = await _last_write(session, a.deployment_id)
        (deleted if w is not None and w.ok else retry).append(a)
    if len(deleted) >= MASS_MIN and len(deleted) > MASS_SHARE * len(ours):
        await _alert(
            session,
            "deployments_vanished",
            {"missing": [a.deployment_id for a in deleted], "of": len(ours)},
        )
        log.error("%d of %d KeyConnect deployments vanished: recreating", len(deleted), len(ours))
        retry, deleted = retry + deleted, []
    for a in deleted:
        if not a.admin_disabled:  # an earlier pass paused it and could not recreate it: only retry the creation
            await _pause_missing(session, a)
            touched.append(a.id)
            report.paused.append(str(a.id))
        retry.append(a)
    if retry:
        ring = ring or _ring()
        for a in retry:
            if await _recreate(session, ll, ring, a):
                report.recreated.append(str(a.id))
    for dep_id, dep in live.items():
        info = dep.get("model_info") or {}
        if info.get("kc_account") or not info.get("db_model"):
            continue  # ours (another status) or from the config file (operator's, not editable)
        try:
            if await _foreign(session, ll, dep_id, dep):
                report.foreign.append(dep_id)
        except LiteLLMError as e:
            log.error("foreign deployment %s not disabled: %s", dep_id, e)
    tenancy.touch(session, touched)
    return report


def _ring() -> KeyRing:
    from ..accounts import service

    return service.get().ring
