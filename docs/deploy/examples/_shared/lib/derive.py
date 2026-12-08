#!/usr/bin/env python3
"""Derive the values the example modules' compose fragments use from the deployment settings, printed as shell
assignments for `eval` (compose-hook). Standard library only.

KEYCONNECT_PUBLIC_URL (required)      scheme://host[:port] users open
KEYCONNECT_LITELLM_ADMIN_HOST         LiteLLM admin host, default gateway.<host>
KEYCONNECT_KC_ADMIN_HOST              Keycloak admin host, default kcadmin.<host>
KEYCONNECT_TLS                        auto (ACME, default) | internal (Caddy's local CA) | files (your certificate
                                      and key: KEYCONNECT_TLS_CERT/KEY) | off (a front proxy ends TLS)
"""

import os
import re
import shlex
import sys
from urllib.parse import urlsplit


def fail(why: str) -> None:
    print(f"KEYCONNECT_PUBLIC_URL: {why}", file=sys.stderr)
    sys.exit(1)


HOSTNAME = re.compile(r"(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*")


def main() -> None:
    raw = os.environ.get("KEYCONNECT_PUBLIC_URL", "")
    u = urlsplit(raw)
    if u.scheme not in ("http", "https") or not u.hostname:
        fail(f"{raw!r} is not an http(s)://host[:port] URL")
    if u.path not in ("", "/") or u.query or u.fragment:
        fail(f"{raw!r} has a path; give scheme://host[:port] only")
    default_port = 443 if u.scheme == "https" else 80
    port = u.port or default_port
    suffix = "" if port == default_port else f":{port}"
    host = u.hostname.lower()
    llm_admin = (os.environ.get("KEYCONNECT_LITELLM_ADMIN_HOST") or f"gateway.{host}").lower()
    kc_admin = (os.environ.get("KEYCONNECT_KC_ADMIN_HOST") or f"kcadmin.{host}").lower()
    # the names go into Caddy, nginx and Traefik configuration: DNS names only (no config syntax can get in)
    for name, value in (("KEYCONNECT_PUBLIC_URL host", host), ("KEYCONNECT_LITELLM_ADMIN_HOST", llm_admin),
                        ("KEYCONNECT_KC_ADMIN_HOST", kc_admin)):  # fmt: skip
        if not HOSTNAME.fullmatch(value):
            fail(f"{name}: {value!r} is not a DNS host name")
    tls = os.environ.get("KEYCONNECT_TLS") or "auto"
    if tls not in ("auto", "internal", "files", "off"):
        print(f"KEYCONNECT_TLS: {tls!r} is not auto, internal, files or off", file=sys.stderr)
        sys.exit(1)
    edge = "http" if tls == "off" or u.scheme == "http" else "https"  # the scheme the edge itself serves
    values = {
        "KC_PUBLIC_SCHEME": u.scheme,
        "KC_PUBLIC_HOST": host,
        "KC_PUBLIC_HOSTPORT": host + suffix,
        "KC_PUBLIC_ORIGIN": f"{u.scheme}://{host}{suffix}",
        "KC_LITELLM_ADMIN_HOST": llm_admin,
        "KC_KC_ADMIN_HOST": kc_admin,
        "KC_LITELLM_ADMIN_ORIGIN": f"{u.scheme}://{llm_admin}{suffix}",
        "KC_KC_ADMIN_ORIGIN": f"{u.scheme}://{kc_admin}{suffix}",
        "KC_SITE_MAIN": f"{edge}://{host}",
        "KC_SITE_LITELLM_ADMIN": f"{edge}://{llm_admin}",
        "KC_SITE_KC_ADMIN": f"{edge}://{kc_admin}",
        "KC_CADDY_TLS": "local_certs" if tls == "internal" else "",
        # per site (Caddy has no global certificate-file option); the edge module mounts the files there
        "KC_CADDY_SITE_TLS": "tls /certs/cert.pem /certs/key.pem" if tls == "files" else "",
    }
    for k, v in values.items():
        print(f"export {k}={shlex.quote(v)}")


if __name__ == "__main__":
    main()
