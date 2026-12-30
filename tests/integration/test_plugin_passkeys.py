"""L2: "Remove passkeys" of a lost device on the real Keycloak (tasks 12.16): passkeys and authenticator apps go, the
password stays, and doing it again is harmless."""

import json
import subprocess
import uuid

from kcstack import COMPOSE
from test_websec_keys import fresh_admin

CODE = """
import asyncio, sys
from keyconnect_api.plugin import kc_users
from keyconnect_api.security import runtime

async def main():
    rt = runtime.get()
    for _ in range(2):
        await kc_users.remove_second_checks(rt, sys.argv[1])
        await kc_users.sign_out(rt, sys.argv[1])

asyncio.run(main())
"""


def test_a_lost_device_leaves_only_the_password(stack):
    kc = fresh_admin(stack)
    passkey = {
        "type": "webauthn-passwordless",
        "userLabel": "Lost phone",
        "secretData": "{}",
        "credentialData": json.dumps({"aaguid": "00000000-0000-0000-0000-000000000000", "credentialId": "AQID"}),
    }
    otp = {
        "type": "otp",
        "userLabel": "Authenticator",
        "secretData": json.dumps({"value": "lost-device-otp-secret"}),
        "credentialData": json.dumps({"subType": "totp", "digits": 6, "period": 30, "algorithm": "HmacSHA1"}),
    }
    password = {"type": "password", "value": uuid.uuid4().hex, "temporary": False}
    r = kc.post(
        "/users",
        json={
            "email": f"lost-{uuid.uuid4().hex[:8]}@test.invalid",
            "enabled": True,
            "credentials": [password, passkey, otp],
        },
    )
    r.raise_for_status()
    uid = r.headers["Location"].rsplit("/", 1)[1]
    kinds = lambda: sorted(c["type"] for c in kc.get(f"/users/{uid}/credentials").json())  # noqa: E731
    try:
        assert kinds() == ["otp", "password", "webauthn-passwordless"]
        subprocess.run(
            [*COMPOSE, "exec", "-T", "keyconnect-api", "/venv/bin/python", "-c", CODE, uid], check=True, text=True
        )
        assert kinds() == ["password"]
    finally:
        kc.delete(f"/users/{uid}")
