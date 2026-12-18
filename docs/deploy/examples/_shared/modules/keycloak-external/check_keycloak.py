#!/usr/bin/env python3
"""Check of an external Keycloak (modular-server-deployment 8.1), run by hooks/preflight in a container on the
setup's network: it must serve under /auth and have the `keyconnect` login theme (no event listener since
keyconnect-owns-membership: KeyConnect reads nothing but sign-in from Keycloak). Each failure names what to install. Reads the server info with a master-realm
admin. Standard library only."""

import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

base = os.environ["KC_KEYCLOAK_URL"].rstrip("/") + "/auth"
ca = os.environ.get("KEYCONNECT_KEYCLOAK_CA", "")
if ca and not os.path.isabs(ca):
    ca = os.path.join(os.environ["KC_DEPLOY_SETUP_DIR"], ca)
ctx = ssl.create_default_context(cafile=ca or None)
problems = []


def get(url, headers=None, data=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, context=ctx, timeout=15) as r:
        return json.loads(r.read())


try:
    get(f"{base}/realms/master/.well-known/openid-configuration")
except (urllib.error.URLError, OSError, ValueError) as e:
    sys.exit(f"Keycloak at {base} does not answer (slot keycloak.url; Keycloak must serve under /auth): {e}")
form = urllib.parse.urlencode(
    {
        "grant_type": "password",
        "client_id": "admin-cli",
        "username": os.environ.get("KC_BOOTSTRAP_ADMIN_USERNAME", ""),
        "password": os.environ.get("KC_BOOTSTRAP_ADMIN_PASSWORD", ""),
    }
).encode()
try:
    token = get(f"{base}/realms/master/protocol/openid-connect/token", data=form)["access_token"]
    info = get(f"{base}/admin/serverinfo", {"Authorization": f"Bearer {token}"})
except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
    sys.exit(f"cannot read Keycloak's server info as KC_BOOTSTRAP_ADMIN_USERNAME (a master-realm admin): {e}")
themes = {t.get("name") for t in info.get("themes", {}).get("login", [])}
if "keyconnect" not in themes:
    problems.append("login theme keyconnect missing: install it in themes/ (from the keyconnect-keycloak image)")
if problems:
    sys.exit("external Keycloak: " + "; ".join(problems))
print(f"external Keycloak at {base}: theme present")
