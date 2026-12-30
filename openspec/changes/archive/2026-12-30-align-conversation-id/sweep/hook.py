"""Throwaway sweep callback: sets litellm_session_id like align-conversation-id plans; records every upstream request, sends none."""
import json, os, httpx, requests
from litellm.integrations.custom_logger import CustomLogger
LOG = open("/x/wire.jsonl", "a", buffering=1)
CUR = {"id": None}
FAKE = {"access_token": "tok", "token": "tok", "expires_in": 3600, "expires_at": 9999999999999, "expiration": 9999999999, "token_type": "Bearer", "tok": "t", "exp": 9999999999}
TOK = ("oauth", "/token?", "/oauth2/token", "token.googleapis", "iam.", "identity/", "sts.")
def rec(method, url, headers, body):
    url = str(url)
    if url.startswith("http://127.0.0.1:4000"): return None
    tok = any(t in url for t in TOK) or url.endswith("/token")
    LOG.write(json.dumps({"case": CUR["id"], "tok": tok, "m": method, "url": url, "h": {k.lower(): v for k, v in headers.items()}, "b": body}) + "\n")
    return tok
def _b(c):
    try: return (c or b"").decode("utf8", "replace")
    except Exception: return repr(c)[:2000]
async def asend(self, request, **kw):
    try: body = _b(await request.aread())
    except Exception: body = "?"
    tok = rec(request.method, request.url, dict(request.headers), body)
    return httpx.Response(200 if tok else 400, json=FAKE if tok else {"error": {"message": "sweep", "type": "invalid_request_error", "code": "sweep"}}, request=request)
def send(self, request, **kw):
    try: body = _b(request.read())
    except Exception: body = "?"
    tok = rec(request.method, request.url, dict(request.headers), body)
    return httpx.Response(200 if tok else 400, json=FAKE if tok else {"error": {"message": "sweep", "type": "invalid_request_error", "code": "sweep"}}, request=request)
httpx.AsyncClient.send = asend; httpx.Client.send = send
def rsend(self, request, **kw):
    b = request.body if isinstance(request.body, (bytes, type(None))) else str(request.body).encode()
    tok = rec(request.method, request.url, dict(request.headers), _b(b))
    r = requests.Response(); r.status_code = 200 if tok else 400; r._content = json.dumps(FAKE if tok else {"error": {"message": "sweep"}}).encode(); r.request = request; r.url = request.url; r.headers["content-type"] = "application/json"
    return r
requests.Session.send = rsend
class H(CustomLogger):
    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        h = {k.lower(): v for k, v in ((data.get("proxy_server_request") or {}).get("headers") or {}).items()}
        CUR["id"] = h.get("x-sweep-case")
        if h.get("x-sweep-sid"): data["litellm_session_id"] = h["x-sweep-sid"]
        return data
hook = H()
