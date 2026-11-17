"""Deployment settings read from the environment (`.env` in compose). No host is hard-coded elsewhere."""

import os
from dataclasses import dataclass

DEFAULT_DOMAIN = "keyconnect.example.com"


@dataclass(frozen=True)
class Settings:
    domain: str
    http_port: int | None  # dev only: plain HTTP on a local port; production is HTTPS on 443

    @property
    def origin(self) -> str:
        if self.http_port:
            return f"http://{self.domain}:{self.http_port}"
        return f"https://{self.domain}"

    @property
    def admin_hosts(self) -> tuple[str, str]:
        return f"gateway.{self.domain}", f"kcadmin.{self.domain}"


def load(env: dict[str, str] | None = None) -> Settings:
    e = os.environ if env is None else env
    port = e.get("KEYCONNECT_HTTP_PORT")
    return Settings(domain=e.get("KEYCONNECT_DOMAIN") or DEFAULT_DOMAIN, http_port=int(port) if port else None)
