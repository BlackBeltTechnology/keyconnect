"""Runs inside the LiteLLM image (see run.py): sets `litellm_session_id` as the plugin does and records what would go
to the provider instead of sending it."""

import json

import httpx
import requests
from keyconnect_plugin import thinking_guard
from litellm.integrations.custom_logger import CustomLogger

LOG = open("/x/wire.jsonl", "a", buffering=1)
CASE = {"id": None}
TOKEN = {
    "access_token": "tok",
    "token": "tok",
    "expires_in": 3600,
    "expires_at": 9999999999999,
    "expiration": 9999999999,
    "token_type": "Bearer",
    "tok": "t",
    "exp": 9999999999,
}
TOKEN_URLS = ("oauth", "/token?", "token.googleapis", "iam.", "identity/", "sts.")
ERROR = {"error": {"message": "recorded", "type": "invalid_request_error", "code": "recorded"}}


def record(method, url, headers, body) -> bool:
    url = str(url)
    token = url.endswith("/token") or any(t in url for t in TOKEN_URLS)
    if not token and method == "POST":
        headers = {k.lower(): v for k, v in headers.items()}
        LOG.write(json.dumps({"case": CASE["id"], "url": url, "headers": headers, "body": body}) + "\n")
    return token


def text(content) -> str:
    return (content or b"").decode("utf8", "replace")


def answer(request, body):
    token = record(request.method, request.url, dict(request.headers), body)
    return httpx.Response(200 if token else 400, json=TOKEN if token else ERROR, request=request)


async def asend(self, request, **_):
    return answer(request, text(await request.aread()))


def send(self, request, **_):
    return answer(request, text(request.read()))


def requests_send(self, request, **_):
    body = request.body if isinstance(request.body, bytes | None) else str(request.body).encode()
    token = record(request.method, request.url, dict(request.headers), text(body))
    r = requests.Response()
    r.status_code, r._content = (200, json.dumps(TOKEN).encode()) if token else (400, json.dumps(ERROR).encode())
    r.request, r.url, r.headers["content-type"] = request, request.url, "application/json"
    return r


httpx.AsyncClient.send = asend
httpx.Client.send = send
requests.Session.send = requests_send


thinking_guard.install()  # as in the running gateway: Claude's Messages requests go out from Python


class Hook(CustomLogger):
    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        headers = {k.lower(): v for k, v in data["proxy_server_request"]["headers"].items()}
        CASE["id"] = headers.get("sweep-case")
        if headers.get("sweep-session"):
            data["litellm_session_id"] = headers["sweep-session"]
        return data


hook = Hook()
