"""Deployment settings read from the environment (`.env` in compose). No host is hard-coded elsewhere.

Every variable keyconnect-api reads is a field below (env name, default, doc); `docs/architecture.md`
lists them all (checked by a test). Secrets have no default: `require(name)` raises `MissingSetting`
where a feature needs one, so a missing secret fails the feature loudly, never silently.
Adding a variable: append a field in your WP's block and a row in docs/architecture.md "Settings".
"""

import dataclasses
import os
from dataclasses import dataclass, field
from typing import Any

DEFAULT_DOMAIN = "keyconnect.example.com"


class MissingSetting(RuntimeError):
    pass


def _v(env: str, default: Any = None, doc: str = "", secret: bool = False) -> Any:
    return field(default=default, repr=not secret, metadata={"env": env, "secret": secret, "doc": doc})


def _s(env: str, doc: str) -> Any:
    return _v(env, None, doc, secret=True)


@dataclass(frozen=True)
class Settings:
    # ---- deployment (WP-release)
    domain: str = _v("KEYCONNECT_DOMAIN", DEFAULT_DOMAIN, "Main host; admin hosts gateway.<domain>, kcadmin.<domain>.")
    http_port: int | None = _v("KEYCONNECT_HTTP_PORT", None, "Dev only: plain HTTP on this port. Unset = HTTPS 443.")
    https_port: int = _v("KEYCONNECT_HTTPS_PORT", 443, "Public HTTPS port; not 443 only for local staging.")
    version: str = _v("KEYCONNECT_VERSION", "dev", "Release version; installers and updates live under it.")
    min_app_version: str = _v("KEYCONNECT_MIN_APP_VERSION", "0.0.0", "Desktop apps below it get 426.")
    web_dist: str = _v("KEYCONNECT_WEB_DIST", "/web", "Built web client directory.")
    downloads_dir: str = _v("KEYCONNECT_DOWNLOADS_DIR", "/downloads", "Installer and update files volume.")
    config_file: str = _v(
        "KEYCONNECT_CONFIG_FILE",
        "/etc/keyconnect/config.yaml",
        "Git-managed config: realm default sharing rules, catalog.acceptNext, compat.claudeCode.",
    )
    database_url: str | None = _s("KEYCONNECT_DATABASE_URL", "postgresql:// URL of the keyconnect database.")
    redis_url: str = _v("KEYCONNECT_REDIS_URL", "redis://redis-kc:6379/0", "redis-kc (ledger, streams, locks).")
    test_clock: bool = _v("KEYCONNECT_TEST_CLOCK", False, "Tests only: honour kc:test:clock_offset_ms.")
    # ---- LiteLLM (WP-sync, WP-gateway)
    litellm_url: str = _v("LITELLM_URL", "http://litellm:4000", "LiteLLM management API (internal).")
    litellm_replicas_host: str = _v(
        "LITELLM_REPLICAS_HOST", "litellm", "Compose DNS name resolving to every LiteLLM replica (map reload)."
    )
    litellm_master_key: str | None = _s("LITELLM_MASTER_KEY", "LiteLLM master key (litellm and keyconnect-api only).")
    litellm_spend_database_url: str | None = _s(
        "LITELLM_SPEND_DATABASE_URL", "Read-only role on LiteLLM spend tables (cost cross-check)."
    )
    model_map_dir: str = _v(
        "KEYCONNECT_MODEL_MAP_DIR",
        "/model-map",
        "Volume with the pinned image's base cost map, keyed by LiteLLM digest.",
    )
    # ---- Keycloak and sessions (WP-sync, WP-websec)
    keycloak_url: str = _v("KEYCLOAK_INTERNAL_URL", "http://keycloak:8080/auth", "Keycloak on the compose network.")
    keycloak_realm: str = _v("KEYCLOAK_REALM", "keyconnect", "Realm name.")
    web_client_id: str = _v("KEYCLOAK_WEB_CLIENT_ID", "kc-web", "Confidential client of the BFF.")
    web_client_secret: str | None = _s("KEYCLOAK_WEB_CLIENT_SECRET", "Secret of kc-web.")
    desktop_client_id: str = _v("KEYCLOAK_DESKTOP_CLIENT_ID", "kc-desktop", "Public PKCE client of the desktop app.")
    gate_client_id: str = _v("KEYCLOAK_GATE_CLIENT_ID", "kc-gate", "Admin-host gate client.")
    gate_client_secret: str | None = _s("KEYCLOAK_GATE_CLIENT_SECRET", "Secret of kc-gate.")
    sync_client_id: str = _v("KEYCLOAK_SYNC_CLIENT_ID", "kc-sync", "Service account for the Keycloak admin API.")
    sync_client_secret: str | None = _s("KEYCLOAK_SYNC_CLIENT_SECRET", "Secret of kc-sync.")
    sessions_client_id: str = _v(
        "KEYCLOAK_SESSIONS_CLIENT_ID",
        "kc-sessions",
        "Service account that deletes revoked desktop offline sessions (manage-users).",
    )
    sessions_client_secret: str | None = _s("KEYCLOAK_SESSIONS_CLIENT_SECRET", "Secret of kc-sessions.")
    events_hmac_secret: str | None = _s("KEYCONNECT_EVENTS_HMAC_SECRET", "HMAC key of the keyconnect-events SPI.")
    session_secret: str | None = _s("KEYCONNECT_SESSION_SECRET", "HMAC key for session ids and CSRF tokens.")
    download_url_secret: str | None = _s("KEYCONNECT_DOWNLOAD_URL_SECRET", "HMAC key for 5-minute installer URLs.")
    hsts_preload: bool = _v("KEYCONNECT_HSTS_PRELOAD", False, "Add `preload` to HSTS (operator choice).")
    ratelimit_signin_per_min: int = _v("KEYCONNECT_RATELIMIT_SIGNIN_PER_MIN", 10, "Sign-ins per minute per IP.")
    ratelimit_api_per_min: int = _v("KEYCONNECT_RATELIMIT_API_PER_MIN", 120, "API calls per minute per user.")
    ratelimit_keys_per_hour: int = _v("KEYCONNECT_RATELIMIT_KEYS_PER_HOUR", 10, "Key creations per hour per user.")
    ratelimit_key_per_min: int = _v(
        "KEYCONNECT_RATELIMIT_KEY_PER_MIN", 120, "`/v1/models*` + count_tokens calls per minute per API key."
    )
    ratelimit_key_ip_per_min: int = _v(
        "KEYCONNECT_RATELIMIT_KEY_IP_PER_MIN", 1200, "`/v1/models*` + count_tokens calls per minute per client IP."
    )
    ratelimit_key_fail_per_min: int = _v(
        "KEYCONNECT_RATELIMIT_KEY_FAIL_PER_MIN", 30, "Unknown API keys looked up per minute per client IP."
    )
    ratelimit_logins_per_10min: int = _v(
        "KEYCONNECT_RATELIMIT_LOGINS_PER_10MIN", 10000, "Sign-in starts (10-minute login records) per 10 min, all IPs."
    )
    # ---- accounts (WP-accounts)
    encryption_key: str | None = _s(
        "KEYCONNECT_ENCRYPTION_KEY", "Current AES-256-GCM key `<key_id>:<base64 32 bytes>` for token blobs."
    )
    encryption_keys_old: str | None = _s(
        "KEYCONNECT_ENCRYPTION_KEYS_OLD", "Comma list of retired `<key_id>:<base64>` keys, decrypt only."
    )
    test_outbound_private_hosts: str = _v(
        "KEYCONNECT_TEST_OUTBOUND_PRIVATE_HOSTS",
        "",
        "Tests only (with KEYCONNECT_TEST_CLOCK): comma list of provider hosts allowed on compose-network addresses.",
    )
    # ---- kpi and alerts (WP-kpi, WP-websec)
    aa_api_key: str | None = _s("ARTIFICIAL_ANALYSIS_API_KEY", "Shared Artificial Analysis key (model insight).")
    alert_webhook_url: str | None = _s("KEYCONNECT_ALERT_WEBHOOK_URL", "Operator alert webhook (may embed a token).")
    alert_interval_s: int = _v("KEYCONNECT_ALERT_INTERVAL_S", 60, "Operator alert evaluation interval (s).")

    @property
    def origin(self) -> str:
        if self.http_port:
            return f"http://{self.domain}:{self.http_port}"
        return self.https_origin(self.domain)

    def https_origin(self, host: str) -> str:
        return f"https://{host}" if self.https_port == 443 else f"https://{host}:{self.https_port}"

    @property
    def admin_hosts(self) -> tuple[str, str]:
        return f"gateway.{self.domain}", f"kcadmin.{self.domain}"

    def require(self, name: str) -> str:
        value = getattr(self, name)
        if not value:
            env = next(f.metadata["env"] for f in dataclasses.fields(self) if f.name == name)
            raise MissingSetting(f"{env} is not set")
        return str(value)


@dataclass(frozen=True)
class Var:
    env: str
    attr: str
    default: Any
    secret: bool
    doc: str


VARS: tuple[Var, ...] = tuple(
    Var(f.metadata["env"], f.name, f.default, f.metadata["secret"], f.metadata["doc"])
    for f in dataclasses.fields(Settings)
)


def _parse(raw: str, default: Any) -> Any:
    if isinstance(default, bool):
        return raw.lower() in ("1", "true", "yes")
    if isinstance(default, int):
        return int(raw)
    return raw


def load(env: dict[str, str] | None = None) -> Settings:
    e = os.environ if env is None else env
    values: dict[str, Any] = {}
    for v in VARS:
        raw = e.get(v.env)
        if not raw:
            continue
        values[v.attr] = int(raw) if v.attr == "http_port" else _parse(raw, v.default)
    return Settings(**values)
