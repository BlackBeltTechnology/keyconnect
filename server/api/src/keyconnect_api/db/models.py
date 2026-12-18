"""KeyConnect Postgres schema (database `keyconnect`), SQLAlchemy 2 models. Frozen in wave 0.

Each section names its owner WP; only that WP edits it, always together with a new migration revision
(expand/contract: add nullable columns or new tables; drop only after a release that stopped using them).
Ids from Keycloak (users, groups) are text; KeyConnect ids are UUIDs. Times are timestamptz (UTC).
Secrets are never stored in clear: provider credentials as AES-GCM blobs (`ciphertext`, `key_id`),
API keys as LiteLLM's hashed token.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

Json = dict[str, Any]
Usd = Numeric(14, 6)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map: ClassVar = {Json: JSONB, datetime: DateTime(timezone=True), Decimal: Usd}


def _now() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


# ======================================================================= membership records (identity, membership)
class Group(Base):
    """A KeyConnect group (membership): id kept from 0.4 (Keycloak ids) or a new uuid string; a rename keeps
    everything. Names are unique among live groups, case-insensitive."""

    __tablename__ = "groups"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    litellm_team_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    deleted_at: Mapped[datetime | None]
    synced_at: Mapped[datetime] = _now()
    created_at: Mapped[datetime] = _now()
    __table_args__ = (
        Index("uq_groups_live_name", func.lower(name), unique=True, postgresql_where=text("deleted_at IS NULL")),
    )


class User(Base):
    """A person, keyed by Keycloak's subject id, created at first sign-in (membership). Email only when verified.
    Home group = the `memberships` row of kind `home`; roles in `roles`."""

    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # Keycloak subject
    username: Mapped[str] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(320))
    display_name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="active", server_default="active")  # active|suspended
    suspended_at: Mapped[datetime | None]
    litellm_user_id: Mapped[str | None] = mapped_column(String(255))  # admins with a seat only
    second_check_at: Mapped[datetime | None]  # realm admins: last level-2 gate sign-in (KeyConnect clock)
    notification_prefs: Mapped[Json] = mapped_column(default=dict)  # ask, answer, login_expiry, gift_almost_gone
    synced_at: Mapped[datetime] = _now()
    created_at: Mapped[datetime] = _now()


class Membership(Base):
    """`kind` home (at most one per user: the tenant) or ask_only."""

    __tablename__ = "memberships"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), default="ask_only", server_default="ask_only")
    synced_at: Mapped[datetime] = _now()
    __table_args__ = (Index("uq_memberships_home", "user_id", unique=True, postgresql_where=text("kind = 'home'")),)


class Role(Base):
    """`keyconnect-admin` (group_id NULL) or `keyconnect-group-admin` of the holder's home group (DB trigger).
    `granted_at` orders the 5 LiteLLM admin seats; `granted_by` = user id, `config` or `migration`."""

    __tablename__ = "roles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(32), primary_key=True)
    group_id: Mapped[str | None] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), index=True)
    granted_by: Mapped[str] = mapped_column(String(64))
    granted_at: Mapped[datetime] = _now()
    __table_args__ = (
        CheckConstraint(
            "(role = 'keyconnect-admin' AND group_id IS NULL)"
            " OR (role = 'keyconnect-group-admin' AND group_id IS NOT NULL)",
            name="role_group",
        ),
    )


class MembershipEffectPending(Base):
    """An effect (keys, teams, redis-kc) that failed after its change committed; reconcile retries it (D2)."""

    __tablename__ = "membership_effects_pending"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    object_type: Mapped[str] = mapped_column(String(16))  # user|group
    object_id: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    __table_args__ = (UniqueConstraint("object_type", "object_id"),)


class GroupSharingRules(Base):
    """Last valid `keyconnect.sharing` group attribute (litellm-admin); realm defaults come from config."""

    __tablename__ = "group_sharing_rules"
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True)
    # {highestLimit, defaultLimit, biggestGift, leftoverMargin, askExpiryDays, providerHighestLimit}
    rules: Mapped[Json]
    raw: Mapped[str | None] = mapped_column(Text)  # last seen attribute value, valid or not
    valid: Mapped[bool] = mapped_column(default=True)
    updated_at: Mapped[datetime] = _now()


class GroupInvite(Base):
    """Group invite (group-administration, D4): ask-only invite of a user, or an email invite with a personal join
    link (`token_hash` = SHA-256 hex; the token is never stored). Status pending|accepted|declined|withdrawn;
    expired = pending past `expires_at`."""

    __tablename__ = "group_invites"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), index=True)
    invitee_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    invitee_email: Mapped[str | None] = mapped_column(String(320))  # lower case
    inviter_id: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = _now()
    expires_at: Mapped[datetime]
    answered_at: Mapped[datetime | None]
    __table_args__ = (
        CheckConstraint("invitee_user_id IS NOT NULL OR invitee_email IS NOT NULL", name="invitee"),
        Index(
            "uq_group_invites_pending_user",
            "group_id",
            "invitee_user_id",
            unique=True,
            postgresql_where=text("status = 'pending' AND invitee_user_id IS NOT NULL"),
        ),
        Index(
            "uq_group_invites_pending_email",
            "group_id",
            func.lower(invitee_email),
            unique=True,
            postgresql_where=text("status = 'pending' AND invitee_email IS NOT NULL"),
        ),
    )


class InviteLink(Base):
    """Shareable join link of a group (D17): token hash only; `max_uses` NULL = no limit; `uses` counted atomically
    on accept. Deleted 30 days after expiry."""

    __tablename__ = "invite_links"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _now()
    expires_at: Mapped[datetime] = mapped_column(index=True)
    max_uses: Mapped[int | None] = mapped_column(Integer)
    uses: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    revoked_at: Mapped[datetime | None]
    revoked_by: Mapped[str | None] = mapped_column(String(64))


class ApiKey(Base):
    """A LiteLLM team key bound to one user (`kc_user`). Secret shown once; only the hash is kept."""

    __tablename__ = "api_keys"
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    group_id: Mapped[str | None] = mapped_column(ForeignKey("groups.id"))  # current team
    name: Mapped[str] = mapped_column(String(64))
    prefix: Mapped[str] = mapped_column(String(16))  # e.g. "sk-kc-AbCd"
    token_hash: Mapped[str] = mapped_column(String(128), unique=True)  # LiteLLM hashed token
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|suspended|revoked
    suspended_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    last_used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _now()
    __table_args__ = (
        # one listed key per name and user (case-insensitive in the route; exact here, the double-submit race backstop)
        Index("uq_api_keys_user_name", "user_id", "name", unique=True, postgresql_where=text("status <> 'revoked'")),
    )


class DeviceGrant(Base):
    """Device sign-in for tools (pi `/login keyconnect`, group-admins-and-admin-plugin D23): one pending approval.
    Only HMACs of the device code (the tool's secret) and the user code (typed on `/device`) are kept; 10 minutes,
    single use (`pending` -> `approved`|`denied` -> `used` when the key is handed to the tool)."""

    __tablename__ = "device_grants"
    id: Mapped[uuid.UUID] = _uuid_pk()
    device_code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    client: Mapped[str] = mapped_column(String(32))  # "pi"
    device_name: Mapped[str] = mapped_column(String(64))  # "work-laptop"
    ip: Mapped[str] = mapped_column(String(64))  # where the sign-in started, shown on the approval page
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|approved|denied|used
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))  # who approved
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime] = mapped_column(index=True)


class LitellmWriteLog(Base):
    """Every write KeyConnect makes to LiteLLM (desired state, admin edit/delete detection)."""

    __tablename__ = "litellm_write_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    object_type: Mapped[str] = mapped_column(String(16))  # deployment|key|team|user|settings
    object_id: Mapped[str] = mapped_column(String(255))
    op: Mapped[str] = mapped_column(String(16))  # new|update|delete|block|unblock
    fields: Mapped[Json] = mapped_column(default=dict)  # written field names -> value hash (never secrets)
    ok: Mapped[bool]
    error: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = _now()
    __table_args__ = (Index(None, "object_type", "object_id", "at"),)


# ======================================================================= accounts (WP-accounts)
class ProviderDefinition(Base):
    """Versioned provider data (endpoints, client id, loopback, headers, quota endpoint, plan, fee default)."""

    __tablename__ = "provider_definitions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # e.g. claude-max
    version: Mapped[int] = mapped_column(primary_key=True)
    family: Mapped[str] = mapped_column(String(32))  # billing provider: anthropic, openai, google, ...
    definition: Mapped[Json]
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = _now()


class Account(Base):
    """A connected subscription or API-key account = one wildcard LiteLLM deployment (+ desired state)."""

    __tablename__ = "accounts"
    id: Mapped[uuid.UUID] = _uuid_pk()
    # None: a group account (D24), owned by `group_id`, used only through the group's spare tokens
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    group_id: Mapped[str | None] = mapped_column(ForeignKey("groups.id"), index=True)
    managed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))  # who connected it
    # D18: an API-key account with no owner and no group, used by every group after own accounts and spare tokens
    shared_all: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    # group id (or "*" = every other group) -> percent of the weekly budget; no entry = an even split
    shared_caps: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    key_end: Mapped[str | None] = mapped_column(String(4))  # shared provider: the key's last 4 characters, shown
    provider_id: Mapped[str] = mapped_column(String(64))
    provider_version: Mapped[int]
    family: Mapped[str] = mapped_column(String(32))
    plan: Mapped[str] = mapped_column(String(32))  # subscription_window|subscription_requests|metered|prepaid|...
    label: Mapped[str] = mapped_column(String(128))
    provider_account_id: Mapped[str] = mapped_column(String(320))  # subject or email from the provider
    provider_email: Mapped[str | None] = mapped_column(String(320))  # shown to the owner only, never to the group
    status: Mapped[str] = mapped_column(String(24), default="active")
    # active|needs_login|refresh_failing|paused|admin_disabled|removed|disconnected
    paused_by: Mapped[str | None] = mapped_column(String(16))  # keyconnect|admin
    admin_disabled: Mapped[bool] = mapped_column(default=False)
    admin_removed: Mapped[bool] = mapped_column(default=False)
    deployment_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    models: Mapped[list[str]] = mapped_column(JSONB, default=list)  # allow-list (`kc_models`)
    models_etag: Mapped[str | None] = mapped_column(String(255))
    models_checked_at: Mapped[datetime | None]
    weekly_budget_usd: Mapped[int | None]  # dollar plans: whole dollars 1..100000
    subscription_fee_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))  # detected price or the owner's
    plan_name: Mapped[str | None] = mapped_column(String(48))  # detected plan ("Ultra"); "" unknown, None not read
    fee_by_owner: Mapped[bool] = mapped_column(default=False, server_default=text("false"))  # owner fee wins
    # sharing settings (written by WP-sharing through the app API)
    sharing_enabled: Mapped[bool] = mapped_column(default=False)
    limit_pct: Mapped[int | None] = mapped_column(SmallInteger)
    leftovers_enabled: Mapped[bool] = mapped_column(default=False)
    connected_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    __table_args__ = (
        CheckConstraint("owner_id IS NOT NULL OR group_id IS NOT NULL OR shared_all", name="owner_or_group"),
        # one provider account once per deployment (disconnected rows keep history)
        Index(
            "uq_accounts_provider_identity",
            "family",
            "provider_account_id",
            unique=True,
            postgresql_where=text("status <> 'disconnected'"),
        ),
    )


class AccountCredential(Base):
    """Current token pair / API key, AES-GCM encrypted (`ciphertext` = nonce || ct || tag)."""

    __tablename__ = "account_credentials"
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_id: Mapped[str] = mapped_column(String(32))  # which KEYCONNECT_ENCRYPTION_KEY encrypted it
    access_expires_at: Mapped[datetime | None]
    refresh_expires_at: Mapped[datetime | None]
    issued_at: Mapped[datetime | None]
    last_refresh_at: Mapped[datetime | None]
    last_used_at: Mapped[datetime | None]
    next_refresh_at: Mapped[datetime | None] = mapped_column(index=True)
    refresh_failures: Mapped[int] = mapped_column(default=0)
    first_failure_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(String(64))  # error class only, never provider text
    expiry_notified_for: Mapped[datetime | None]  # "expiring soon" sent for this refresh expiry
    deployment_synced: Mapped[bool] = mapped_column(default=True)  # last /model/update with this token succeeded
    updated_at: Mapped[datetime] = _now()


class PendingRefresh(Base):
    """New token pair written before use; crash recovery tries it first."""

    __tablename__ = "pending_refresh"
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_id: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = _now()


class PendingLogin(Base):
    """Server-run provider login (PKCE or device code). At most 3 open per user, 10 minutes, single use."""

    __tablename__ = "pending_logins"
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    provider_id: Mapped[str] = mapped_column(String(64))
    provider_version: Mapped[int]
    account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("accounts.id"))  # re-login
    kind: Mapped[str] = mapped_column(String(8))  # pkce|device
    state_hash: Mapped[str | None] = mapped_column(String(128), unique=True)
    secret_blob: Mapped[bytes] = mapped_column(LargeBinary)  # encrypted PKCE verifier or device code
    key_id: Mapped[str] = mapped_column(String(32))
    redirect_uri: Mapped[str | None] = mapped_column(String(512))
    poll_interval_s: Mapped[int | None]
    options: Mapped[Json] = mapped_column(default=dict)  # weekly budget, fee entered at connect
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|done|expired|denied|failed|cancelled
    result_account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _now()


class QuotaSnapshot(Base):
    """Latest window snapshot per account and window (also live in redis-kc `kc:win:*`)."""

    __tablename__ = "quota_snapshots"
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    window: Mapped[str] = mapped_column(String(8), primary_key=True)  # 5h|1d|7d|1mo|...
    used_pct: Mapped[float]
    reset_at: Mapped[datetime | None]
    source: Mapped[str] = mapped_column(String(16))  # header|endpoint
    observed_at: Mapped[datetime]


# ======================================================================= sharing (WP-sharing)
class Ask(Base):
    __tablename__ = "asks"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    asker_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))  # percent or USD per week
    unit: Mapped[str] = mapped_column(String(4))  # pct|usd
    duration: Mapped[str] = mapped_column(String(8))  # 1d|1w|until_stopped
    message: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="open")  # open|yes|no|expired|closed
    close_reason: Mapped[str | None] = mapped_column(String(32))
    gift_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    expires_at: Mapped[datetime]
    answered_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = _now()
    __table_args__ = (
        Index(
            "uq_asks_open_per_asker_account",
            "asker_id",
            "account_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )


class Gift(Base):
    """Rolling gift: N% of every window (or USD per rolling 7 days) of an account, inside the owner's limit."""

    __tablename__ = "gifts"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"))
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    giver_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    receiver_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    ask_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("asks.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    unit: Mapped[str] = mapped_column(String(4))  # pct|usd
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|paused|ended
    end_reason: Mapped[str | None] = mapped_column(String(32))
    approved_at: Mapped[datetime] = _now()  # queue order of gifts
    ends_at: Mapped[datetime | None]  # None = until stopped
    ended_at: Mapped[datetime | None]
    almost_gone_notified: Mapped[Json] = mapped_column(default=dict)  # window -> reset epoch already notified


class QueueItem(Base):
    """A person's ordered queue: own accounts, gifts, then `spare` (always last)."""

    __tablename__ = "queue_items"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))  # own|gift|spare
    account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    gift_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("gifts.id", ondelete="CASCADE"))


class AppEventRow(Base):
    """Notifications outbox for /api/app/events (SSE id = `id`), kept 14 days."""

    __tablename__ = "app_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(32))  # keyconnect_plugin.events.AppEventType
    payload: Mapped[Json] = mapped_column(default=dict)
    dedupe_key: Mapped[str | None] = mapped_column(String(255), unique=True)  # once-only notifications
    created_at: Mapped[datetime] = _now()
    __table_args__ = (Index(None, "user_id", "id"),)


# ======================================================================= gateway state and catalog (WP-gateway)
class Cooldown(Base):
    """Persisted copy of `kc:cool:*` (written from the signal stream, rehydrated at start)."""

    __tablename__ = "cooldowns"
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    until: Mapped[datetime]
    reason: Mapped[str] = mapped_column(String(16))
    streak_429: Mapped[int] = mapped_column(default=0)
    streak_5xx: Mapped[int] = mapped_column(default=0)
    updated_at: Mapped[datetime] = _now()


class CatalogVersion(Base):
    """One catalog download (models.dev or OpenRouter), accepted or rejected."""

    __tablename__ = "catalog_versions"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(16))  # models.dev|openrouter
    fetched_at: Mapped[datetime] = _now()
    sha256: Mapped[str] = mapped_column(String(64))
    model_count: Mapped[int]
    accepted: Mapped[bool]
    reject_reason: Mapped[str | None] = mapped_column(Text)
    accept_next_used: Mapped[bool] = mapped_column(default=False)
    payload: Mapped[Json | None]  # normalised copy for accepted versions only


class ServedMap(Base):
    """A served LiteLLM model cost map: base map of the LiteLLM digest overlaid with a catalog version."""

    __tablename__ = "served_maps"
    kc_map_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    litellm_digest: Mapped[str] = mapped_column(String(80))
    catalog_version_id: Mapped[int | None] = mapped_column(ForeignKey("catalog_versions.id"))
    payload: Mapped[Json]
    live: Mapped[bool] = mapped_column(default=False)
    replicas_confirmed: Mapped[Json] = mapped_column(default=dict)  # replica -> confirmed_at
    created_at: Mapped[datetime] = _now()


class CatalogEvent(Base):
    """Large price/context changes, tier-kept changes, rejected fields (logged for review)."""

    __tablename__ = "catalog_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    catalog_version_id: Mapped[int] = mapped_column(ForeignKey("catalog_versions.id"))
    model_id: Mapped[str] = mapped_column(String(255))
    field: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(32))  # big_change|tiers_kept|field_rejected
    old: Mapped[Json | None]
    new: Mapped[Json | None]
    at: Mapped[datetime] = _now()


# ======================================================================= usage KPIs (WP-kpi)
class RequestEventRow(Base):
    """One model request (keyconnect_plugin.events.RequestEvent), kept 90 days."""

    __tablename__ = "request_events"
    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)  # litellm_call_id
    ts: Mapped[datetime]
    user_id: Mapped[str] = mapped_column(String(64))
    group_id: Mapped[str] = mapped_column(String(64))  # group at request time
    account_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    source: Mapped[str] = mapped_column(String(8))  # own|gift|spare|none
    gift_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    gift_giver_id: Mapped[str | None] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(255))
    provider_family: Mapped[str | None] = mapped_column(String(32))
    dialect: Mapped[str] = mapped_column(String(16))
    streamed: Mapped[bool] = mapped_column(default=False)
    status_class: Mapped[str] = mapped_column(String(24))
    origin: Mapped[str] = mapped_column(String(16))
    http_status: Mapped[int] = mapped_column(SmallInteger)
    error_type: Mapped[str | None] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cache_read_tokens: Mapped[int] = mapped_column(default=0)
    cost_list_usd: Mapped[Decimal] = mapped_column(default=0)
    cost_actual_usd: Mapped[Decimal | None]
    cost_estimate: Mapped[bool] = mapped_column(default=False)
    window_pct: Mapped[float | None]
    failover: Mapped[bool] = mapped_column(default=False)
    sticky: Mapped[bool] = mapped_column(default=False)
    pinned: Mapped[bool | None] = mapped_column(server_default=text("false"))  # 0002: sticky rate denominator
    ttft_ms: Mapped[int | None]
    latency_ms: Mapped[int | None]
    __table_args__ = (
        Index(None, "group_id", "ts"),
        Index(None, "user_id", "ts"),
        Index(None, "account_id", "ts"),
        Index(None, "ts"),
    )


class RequestRollup(Base):
    """0003: sums of `request_events` per bucket (3600 s, 86400 s), kept by a statement trigger (P311 reads)."""

    __tablename__ = "request_rollup"
    bucket_s: Mapped[int] = mapped_column(primary_key=True)
    t: Mapped[datetime] = mapped_column(primary_key=True)
    group_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    model: Mapped[str] = mapped_column(String(255), primary_key=True)
    provider_family: Mapped[str] = mapped_column(String(32), primary_key=True)  # '' when unknown
    source: Mapped[str] = mapped_column(String(8), primary_key=True)
    status_class: Mapped[str] = mapped_column(String(24), primary_key=True)
    requests: Mapped[int] = mapped_column(BigInteger)
    input_tokens: Mapped[int] = mapped_column(BigInteger)
    output_tokens: Mapped[int] = mapped_column(BigInteger)
    cache_read_tokens: Mapped[int] = mapped_column(BigInteger)
    cost_list_usd: Mapped[Decimal] = mapped_column(Numeric())
    cache_hit_n: Mapped[int] = mapped_column(BigInteger)
    cost_estimate_n: Mapped[int] = mapped_column(BigInteger)
    failover_n: Mapped[int] = mapped_column(BigInteger)
    sticky_n: Mapped[int] = mapped_column(BigInteger)
    pinned_n: Mapped[int] = mapped_column(BigInteger)


class RequestRollupHist(Base):
    """0003: log-binned TTFT (1), latency (2), output speed (3) of successful requests per bucket, group, model."""

    __tablename__ = "request_rollup_hist"
    bucket_s: Mapped[int] = mapped_column(primary_key=True)
    t: Mapped[datetime] = mapped_column(primary_key=True)
    group_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    model: Mapped[str] = mapped_column(String(255), primary_key=True)
    metric: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    bin: Mapped[int] = mapped_column(primary_key=True)
    n: Mapped[int] = mapped_column(BigInteger)
    total: Mapped[float]


class ModelInsight(Base):
    """Daily Artificial Analysis copy (display only)."""

    __tablename__ = "model_insight"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    fetched_at: Mapped[datetime] = _now()
    payload: Mapped[Json]


class ModelInsightMap(Base):
    """Explicit AA id -> KeyConnect model id mapping; unmapped AA ids are flagged, never guessed."""

    __tablename__ = "model_insight_map"
    aa_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    model_id: Mapped[str | None] = mapped_column(String(255))  # None = unmatched
    updated_at: Mapped[datetime] = _now()


# ======================================================================= web security (WP-websec)
class WebSession(Base):
    """BFF session (`__Host-` cookie holds an opaque id; only its hash is stored) or admin-gate session."""

    __tablename__ = "web_sessions"
    id_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))  # web|gate
    host: Mapped[str] = mapped_column(String(255))  # gate sessions are host-scoped
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    keycloak_sid: Mapped[str | None] = mapped_column(String(255), index=True)  # back-channel logout
    token_blob: Mapped[bytes] = mapped_column(LargeBinary)  # encrypted OIDC tokens
    key_id: Mapped[str] = mapped_column(String(32))
    csrf_hash: Mapped[str] = mapped_column(String(64))
    auth_time: Mapped[datetime | None]
    acr: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _now()
    last_seen_at: Mapped[datetime] = _now()
    idle_expires_at: Mapped[datetime]
    absolute_expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


class Device(Base):
    """Desktop offline session, listed with Revoke in the web client."""

    __tablename__ = "devices"
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    keycloak_session_id: Mapped[str] = mapped_column(String(255), unique=True)
    label: Mapped[str] = mapped_column(String(64))
    app_version: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = _now()
    last_seen_at: Mapped[datetime] = _now()
    revoked_at: Mapped[datetime | None]


class GateAccessLog(Base):
    """Admin-host requests seen by /internal/authz (actor attribution of LiteLLM-side edits, 2 minutes)."""

    __tablename__ = "gate_access_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _now()
    user_id: Mapped[str] = mapped_column(String(64))
    host: Mapped[str] = mapped_column(String(255))
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(1024))  # no query string
    __table_args__ = (Index(None, "at"),)


class AuditEvent(Base):
    """Append-only (DB trigger rejects UPDATE and DELETE of rows younger than 1 year), kept 1 year."""

    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _now()
    actor: Mapped[str] = mapped_column(String(255))  # user id, "keyconnect", "unknown admin (LiteLLM admin site)"
    action: Mapped[str] = mapped_column(String(64))  # key.create, gift.stop, reconcile.restore, keycloak.admin, ...
    object_type: Mapped[str | None] = mapped_column(String(32))
    object_id: Mapped[str | None] = mapped_column(String(255))
    group_id: Mapped[str | None] = mapped_column(String(64))
    before: Mapped[Json | None]
    after: Mapped[Json | None]
    source: Mapped[str] = mapped_column(String(32))  # web|app|sync|reconcile|keycloak|system
    __table_args__ = (Index(None, "at"),)


class OperatorAlert(Base):
    """One open incident per key: one alert, one resolved alert."""

    __tablename__ = "operator_alerts"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    incident: Mapped[str] = mapped_column(String(128))  # e.g. backup_failure, catalog_stale, reconcile_drift
    detail: Mapped[Json] = mapped_column(default=dict)
    opened_at: Mapped[datetime] = _now()
    resolved_at: Mapped[datetime | None]
    sent_open: Mapped[bool] = mapped_column(default=False)
    sent_resolved: Mapped[bool] = mapped_column(default=False)
    __table_args__ = (
        Index(
            "uq_operator_alerts_open_incident", "incident", unique=True, postgresql_where=text("resolved_at IS NULL")
        ),
    )


# ======================================================================= settings (WP-release)
class Setting(Base):
    """Small key/value state: `schema.release` (rollback guard), `catalog.accept_next_used`, sync cursors."""

    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[Json]
    updated_at: Mapped[datetime] = _now()
