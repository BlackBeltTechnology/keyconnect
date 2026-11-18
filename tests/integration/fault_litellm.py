"""WP-accounts L2: a transparent proxy in front of LiteLLM's management API that can fail chosen paths.

keyconnect-api talks to it (`LITELLM_URL` in `accounts_compose.yaml`); every call is forwarded to the real
LiteLLM unless a scripted fault for its path is pending. Control:
  POST /_fault {"path": "/model/delete", "statuses": [500, 500]}   next answers for that path
  POST /_fault/delay {"seconds": 30}                              hold every forwarded call that long first
  POST /_fault/reset                                              drop faults, the delay and the call log
  GET  /_fault/calls                                              [{path, status, t, body}] in order
`python fault_litellm.py <upstream> [port]`.
"""

import asyncio
import json
import sys
import time
from typing import Any

import httpx
from fastapi import FastAPI, Request, Response

UPSTREAM = sys.argv[1] if len(sys.argv) > 1 else "http://litellm:4000"
faults: dict[str, list[int]] = {}
calls: list[dict[str, Any]] = []
delay = {"seconds": 0.0}
app = FastAPI()
http = httpx.AsyncClient(base_url=UPSTREAM, timeout=60)


@app.post("/_fault")
async def _fault(request: Request) -> dict:
    b = await request.json()
    faults.setdefault(b["path"], []).extend(b["statuses"])
    return {}


@app.post("/_fault/delay")
async def _delay(request: Request) -> dict:
    delay["seconds"] = float((await request.json())["seconds"])
    return {}


@app.post("/_fault/reset")
async def _reset() -> dict:
    delay["seconds"] = 0.0
    faults.clear()
    calls.clear()
    return {}


@app.get("/_fault/calls")
async def _calls() -> list:
    return calls


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def forward(path: str, request: Request) -> Response:
    p = "/" + path
    raw = await request.body()
    body = json.loads(raw) if raw and p.startswith("/model/") else None
    if faults.get(p):
        status = faults[p].pop(0)
        calls.append({"path": p, "status": status, "t": time.time(), "body": body})
        return Response(b'{"error": {"message": "injected fault"}}', status, media_type="application/json")
    if delay["seconds"]:
        await asyncio.sleep(delay["seconds"])
    headers = {k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")}
    r = await http.request(request.method, p, params=request.query_params, content=raw, headers=headers)
    calls.append({"path": p, "status": r.status_code, "t": time.time(), "body": body})
    out = {
        k: v
        for k, v in r.headers.items()
        if k.lower() not in ("content-length", "transfer-encoding", "content-encoding")
    }
    return Response(r.content, r.status_code, headers=out)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(sys.argv[2]) if len(sys.argv) > 2 else 4000)
