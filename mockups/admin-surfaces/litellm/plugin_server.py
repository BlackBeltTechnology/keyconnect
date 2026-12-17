"""Mock KeyConnect plugin backend for the LiteLLM admin site (mockups only, not production code).

Serves the plugin UI at /kc-plugin/ and the two routes LiteLLM's plugin contract asks for:
  GET  /kc-plugin/api/plugin-manifest
  POST /kc-plugin/api/plugin-auth   {session_claim} -> decrypted claim, after the checks design D8 plans
The claim is a Fernet token keyed with HMAC-SHA256(LITELLM_SALT_KEY, "keyconnect"), exactly as
litellm/proxy/plugin_routes.py derives it. Only the derived key is needed here (KC_PLUGIN_AUTH_KEY);
for the mock it is derived from LITELLM_SALT_KEY at start.

Run: uv run python mockups/admin-surfaces/litellm/plugin_server.py   (port 4610, env LITELLM_SALT_KEY)
"""

import base64
import hashlib
import hmac
import json
import os
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

ROOT = Path(__file__).resolve().parent.parent  # mockups/admin-surfaces
PLUGIN = "keyconnect"
PREFIX = "/kc-plugin"
PORT = int(os.environ.get("KC_PLUGIN_PORT", "4610"))

salt = os.environ["LITELLM_SALT_KEY"].encode()
FERNET = Fernet(base64.urlsafe_b64encode(hmac.new(salt, PLUGIN.encode(), hashlib.sha256).digest()))

MANIFEST = {
    "name": PLUGIN,
    "display_name": "KeyConnect",
    "version": "0.0.0-mock",
    "nav_items": [
        {"key": "groups", "label": "Groups", "icon": "TeamOutlined", "path": "/"},
        {"key": "models", "label": "Models", "icon": "UnorderedListOutlined", "path": "/#models"},
        {"key": "providers", "label": "Providers", "icon": "ApiOutlined", "path": "/#providers"},
        {"key": "people", "label": "People", "icon": "UserOutlined", "path": "/#people"},
        {"key": "keys", "label": "Keys", "icon": "KeyOutlined", "path": "/#keys"},
        {"key": "pool", "label": "Accounts", "icon": "DatabaseOutlined", "path": "/#pool"},
        {"key": "requests", "label": "Requests", "icon": "SwapOutlined", "path": "/#requests"},
        {"key": "health", "label": "Health", "icon": "HeartOutlined", "path": "/#health"},
        {"key": "audit", "label": "Audit log", "icon": "HistoryOutlined", "path": "/#audit"},
    ],
    "capabilities": ["groups", "models", "providers", "people", "keys", "accounts", "requests", "health", "audit"],
}

# The mock's membership store: LiteLLM user ids (Keycloak ids in production) that hold keyconnect-admin.
ADMINS = {"default_user_id", "admin", "litellm-dashboard"}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def _json(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def translate_path(self, path: str) -> str:
        if path.startswith(PREFIX):
            path = path[len(PREFIX):] or "/"
        if path in ("/", "") or path.startswith("/?") or path.startswith("/#"):
            path = "/plugin.html"
        elif path.split("?")[0] == "/start":  # admin-host front door (design D14), LiteLLM's ROOT_REDIRECT_URL
            path = "/start.html"
        return super().translate_path(path)

    def do_GET(self) -> None:
        if self.path.startswith(f"{PREFIX}/api/plugin-manifest"):
            return self._json(200, MANIFEST)
        if not self.path.startswith(PREFIX):
            self.send_error(404)
            return
        super().do_GET()

    def do_POST(self) -> None:
        if not self.path.startswith(f"{PREFIX}/api/plugin-auth"):
            return self._json(404, {"detail": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            claim = json.loads(FERNET.decrypt(body["session_claim"].encode()))
        except (InvalidToken, KeyError, ValueError):
            return self._json(401, {"detail": "claim does not decrypt with the keyconnect key"})
        if claim.get("plugin") != PLUGIN:
            return self._json(401, {"detail": f"claim is for plugin {claim.get('plugin')!r}"})
        if float(claim.get("exp", 0)) < time.time():
            return self._json(401, {"detail": "claim expired"})
        if not claim.get("user_id"):
            return self._json(401, {"detail": "no user in claim"})
        # Production: map user_id to the Keycloak user and require keyconnect-admin in the membership store.
        # LiteLLM's role (proxy_admin) is never trusted: admin = keyconnect-admin from the membership store.
        member = claim["user_id"] in ADMINS
        if not member:
            return self._json(403, {"detail": "not a KeyConnect admin"})
        self.log_message("claim ok: %s", {k: claim.get(k) for k in ("plugin", "user_id", "user_role", "exp")})
        return self._json(200, {k: claim.get(k) for k in ("plugin", "user_id", "user_role", "exp")})


if __name__ == "__main__":
    print(f"KeyConnect plugin mock on http://localhost:{PORT}{PREFIX}/")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
