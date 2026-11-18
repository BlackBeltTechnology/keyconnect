"""Spike probe (tasks 2.8, 2.9, 2.14): a CustomLogger that records which hooks run and what they see.

Loaded into LiteLLM by ops/compose.spike-2.yaml (`litellm_settings.callbacks: kc_spike_probe.probe`).
Every hook call is appended as JSON to the redis-kc list `kc:spike:hooks`; responses pass through unchanged.
Test-only switches (never production behaviour):
- model name containing `kc-refuse` -> the pre-call hook raises a KeyConnect-style 429 refusal (2.9).
- redis key `kc:spike:guard` = "1" -> prototype output guard for empty answers (2.14).
- redis key `kc:spike:strip` = "a,b" -> the pre-call hook pops those top-level fields (2.7 allowlist prototype).
"""

import json
import time

import redis.asyncio as aioredis
from fastapi import HTTPException
from litellm.integrations.custom_logger import CustomLogger

KEY = "kc:spike:hooks"


def _route(data: dict | None) -> str | None:
    psr = (data or {}).get("proxy_server_request") or {}
    url = psr.get("url")
    return str(url).split("://", 1)[-1].split("/", 1)[-1] if url else None


def _cid(data: dict | None) -> str | None:
    return (data or {}).get("litellm_call_id")


CONV_HEADERS = (
    "x-session-id",
    "session-id",
    "session_id",
    "x-client-request-id",
    "x-session-affinity",
    "x-claude-code-session-id",
)


def _conv(data: dict) -> dict:
    """What a conversation-key reader in the pre-call hook can see (2.6)."""
    psr_h = ((data.get("proxy_server_request") or {}).get("headers")) or {}
    md = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    lmd = data.get("litellm_metadata") if isinstance(data.get("litellm_metadata"), dict) else {}
    return {
        "prompt_cache_key": data.get("prompt_cache_key"),
        "previous_response_id": data.get("previous_response_id"),
        "metadata.user_id": md.get("user_id"),
        "litellm_metadata.user_id": lmd.get("user_id"),
        "psr_header_names": sorted(psr_h)[:60],
        "conv_headers": {k: v for k, v in psr_h.items() if k.lower() in CONV_HEADERS},
        "md_headers": {k: v for k, v in (md.get("headers") or {}).items() if k.lower() in CONV_HEADERS},
    }


def _deployment_id(data: dict | None) -> str | None:
    for bucket in ("metadata", "litellm_metadata"):
        mi = ((data or {}).get(bucket) or {}).get("model_info") or {}
        if mi.get("id"):
            return mi["id"]
    return None


def _exc(e: BaseException) -> dict:
    resp = getattr(e, "response", None)
    headers = getattr(e, "headers", None) or getattr(resp, "headers", None)
    return {
        "cls": type(e).__name__,
        "module": type(e).__module__,
        "mro": [c.__name__ for c in type(e).__mro__][:6],
        "status_code": getattr(e, "status_code", None),
        "llm_provider": getattr(e, "llm_provider", None),
        "model": getattr(e, "model", None),
        "has_response": resp is not None,
        "response_status": getattr(resp, "status_code", None),
        "header_names": sorted(dict(headers).keys())[:40] if headers else None,
        "litellm_debug_info": (getattr(e, "litellm_debug_info", None) or "")[:200] or None,
        "num_retries": getattr(e, "num_retries", None),
        "attrs": sorted(k for k in vars(e) if not k.startswith("__"))[:40],
        "req_url": _req_url(resp),
        "litellm_response_headers": sorted(dict(getattr(e, "litellm_response_headers", None) or {}).keys())[:30],
        "resp_header_names": sorted(dict(getattr(resp, "headers", None) or {}).keys())[:30]
        if resp is not None
        else None,
        "message": str(getattr(e, "message", None) or getattr(e, "detail", None) or e)[:300],
    }


def _req_url(resp) -> str | None:
    try:
        return str(resp.request.url)
    except Exception:
        return None


def _resp_summary(r) -> dict:
    out: dict = {"type": type(r).__name__}
    try:
        d = r if isinstance(r, dict) else r.model_dump()
    except Exception:
        return out
    if "output" in d:
        out["output_len"] = len(d.get("output") or [])
        out["status"] = d.get("status")
    if "choices" in d:
        out["choices_len"] = len(d.get("choices") or [])
        ch = (d.get("choices") or [{}])[0] if d.get("choices") else {}
        msg = ch.get("message") or {}
        out["content"] = msg.get("content")
        out["tool_calls"] = len(msg.get("tool_calls") or [])
        out["finish_reason"] = ch.get("finish_reason")
    if "content" in d and d.get("type") == "message":
        out["content_len"] = len(d.get("content") or [])
        out["stop_reason"] = d.get("stop_reason")
    return out


def _chunk_kind(c) -> str:
    if isinstance(c, (bytes, str)):
        s = c.decode() if isinstance(c, bytes) else c
        return "raw:" + s[:60].replace("\n", "|")
    t = getattr(c, "type", None)
    if t is None and isinstance(c, dict):
        t = c.get("type")
    return f"{type(c).__name__}:{t}"


class Probe(CustomLogger):
    def __init__(self):
        super().__init__()
        self.r = aioredis.Redis(host="redis-kc", port=6379)

    async def _rec(self, hook: str, **kw):
        kw.update(hook=hook, at=time.time())
        await self.r.rpush(KEY, json.dumps(kw, default=str))

    async def _guard_mode(self) -> str | None:
        """None = off; "event" = dialect error event (chat: raise); "raise" = raise in every dialect."""
        v = await self.r.get("kc:spike:guard")
        return {b"1": "event", b"event": "event", b"raise": "raise", b"proxyexc": "proxyexc"}.get(v)

    async def _guard_on(self) -> bool:
        return await self._guard_mode() is not None

    # --- proxy call hooks ---
    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        await self._rec(
            "pre_call",
            call_type=str(call_type),
            route=_route(data),
            cid=_cid(data),
            model=data.get("model"),
            stream=data.get("stream"),
            keys=sorted(
                k
                for k in data
                if not k.startswith("litellm") and k not in ("proxy_server_request", "metadata", "secret_fields")
            ),
            conv=_conv(data),
        )
        strip = await self.r.get("kc:spike:strip")
        if strip:  # prototype of the ignorable-fields handling (2.7): pop listed fields explicitly
            popped = {f: data.pop(f) for f in strip.decode().split(",") if f in data}
            await self._rec("pre_call_strip", cid=_cid(data), popped=sorted(popped))
        if "kc-refpx" in str(data.get("model")):  # same refusal as a ProxyException (keeps headers on /v1/messages?)
            from litellm.proxy._types import ProxyException

            raise ProxyException(
                message="spike refusal",
                type="keyconnect_no_room",
                param=None,
                code=429,
                headers={"x-keyconnect-origin": "gateway", "retry-after": "5"},
                provider_specific_fields={"error": {"type": "keyconnect_no_room", "message": "spike refusal"}},
            )
        if "kc-refuse" in str(data.get("model")):
            raise HTTPException(
                status_code=429,
                detail={"error": {"type": "keyconnect_no_room", "message": "spike refusal"}},
                headers={"x-keyconnect-origin": "gateway", "retry-after": "5"},
            )
        return data

    async def async_post_call_success_hook(self, data, user_api_key_dict, response):
        summary = _resp_summary(response)
        await self._rec("post_call_success", route=_route(data), cid=_cid(data), resp=summary)
        mode = await self._guard_mode()
        if mode == "proxyexc" and _empty(summary):
            from litellm.proxy._types import ProxyException

            raise ProxyException(
                message="upstream returned no output items",
                type="keyconnect_empty_output",
                param=None,
                code=502,
                headers={"x-keyconnect-origin": "gateway"},
                provider_specific_fields={"error": {"type": "keyconnect_empty_output"}},
            )
        if mode and _empty(summary):
            raise HTTPException(
                status_code=502,
                detail={"error": {"type": "keyconnect_empty_output", "message": "upstream returned no output items"}},
                headers={"x-keyconnect-origin": "gateway"},
            )
        return response

    async def async_post_call_streaming_iterator_hook(self, user_api_key_dict, response, request_data):
        kinds: list[str] = []
        mode = await self._guard_mode()
        seen_output = False
        try:
            async for chunk in response:
                kind = _chunk_kind(chunk)
                kinds.append(kind)
                t = _norm_type(chunk)
                raw = _raw_text(chunk)
                if raw is not None:  # native /v1/messages: raw SSE bytes, any chunking
                    seen_output = seen_output or "content_block_start" in raw
                    terminal = "message_stop" in raw
                elif t is not None:  # Responses typed events
                    # Not output_item.added: the Claude bridge emits an empty message item for an empty answer.
                    seen_output = (
                        seen_output
                        or t.endswith(".delta")
                        or (t == "response.output_item.done" and _item_has_output(chunk))
                    )
                    terminal = t in ("response.completed", "response.incomplete")
                else:  # chat ModelResponseStream
                    seen_output = seen_output or _stream_chunk_has_output(chunk)
                    terminal = _finish_reason(chunk) is not None
                if mode and terminal and not seen_output:
                    await self._rec(
                        "streaming_iterator_guard",
                        route=_route(request_data),
                        cid=_cid(request_data),
                        mode=mode,
                        kind=kind,
                    )
                    if mode == "proxyexc":  # not an HTTPException: the stream generator serialises it (2.14)
                        from litellm.proxy._types import ProxyException

                        raise ProxyException(
                            message="upstream returned no output items",
                            type="keyconnect_empty_output",
                            param=None,
                            code=502,
                            headers={"x-keyconnect-origin": "gateway"},
                        )
                    if mode == "raise" or (raw is None and t is None):
                        raise HTTPException(
                            status_code=502,
                            detail={
                                "error": {
                                    "type": "keyconnect_empty_output",
                                    "message": "upstream returned no output items",
                                }
                            },
                            headers={"x-keyconnect-origin": "gateway"},
                        )
                    if raw is not None:
                        yield _messages_error(raw)
                    else:
                        yield _failed_event(chunk)
                    return
                yield chunk
        finally:
            await self._rec(
                "streaming_iterator",
                route=_route(request_data),
                cid=_cid(request_data),
                n=len(kinds),
                kinds=kinds if len(kinds) <= 8 else [*kinds[:4], "...", *kinds[-4:]],
                seen_output=seen_output,
            )

    # async_post_call_streaming_hook is deliberately NOT overridden: the proxy passes it the chunk *text* and a
    # returned string replaces the chunk (proxy/utils.py ProxyLogging.async_post_call_streaming_hook), which
    # corrupted /v1/chat/completions streams in a first probe run.

    async def async_post_call_failure_hook(
        self, request_data, original_exception, user_api_key_dict, traceback_str=None
    ):
        await self._rec(
            "post_call_failure",
            route=_route(request_data),
            cid=_cid(request_data),
            model=(request_data or {}).get("model"),
            deployment=_deployment_id(request_data),
            exc=_exc(original_exception),
            request_keys=sorted((request_data or {}).keys())[:60],
        )
        return None

    # --- deployment / logging hooks ---
    async def async_pre_call_deployment_hook(self, kwargs, call_type):
        await self._rec("pre_call_deployment", call_type=str(call_type), cid=kwargs.get("litellm_call_id"))
        return None

    async def async_post_call_success_deployment_hook(self, request_data, response, call_type):
        await self._rec(
            "post_call_success_deployment",
            call_type=str(call_type),
            cid=_cid(request_data),
            resp=_resp_summary(response),
        )
        return None

    async def async_post_call_failure_deployment_hook(self, request_data, exception, call_type, fallback_depth=None):
        await self._rec(
            "post_call_failure_deployment",
            call_type=str(call_type),
            cid=_cid(request_data),
            deployment=_deployment_id(request_data),
            exc=_exc(exception),
        )

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        slo = kwargs.get("standard_logging_object") or {}
        await self._rec(
            "log_success",
            call_type=kwargs.get("call_type"),
            cid=kwargs.get("litellm_call_id"),
            resp=_resp_summary(response_obj),
            stream=kwargs.get("stream"),
            status=slo.get("status"),
            hidden_header_names=sorted(((slo.get("hidden_params") or {}).get("additional_headers") or {}).keys())[:30],
        )

    async def async_log_failure_event(self, kwargs, response_obj, start_time, end_time):
        slo = kwargs.get("standard_logging_object") or {}
        e = kwargs.get("exception")
        await self._rec(
            "log_failure",
            call_type=kwargs.get("call_type"),
            cid=kwargs.get("litellm_call_id"),
            exc=_exc(e) if isinstance(e, BaseException) else str(e)[:200],
            error_information=slo.get("error_information"),
            status=slo.get("status"),
        )


def _empty(summary: dict) -> bool:
    if "output_len" in summary:
        return summary["output_len"] == 0
    if "choices_len" in summary:
        return summary["choices_len"] == 0 or (not summary.get("content") and not summary.get("tool_calls"))
    if "content_len" in summary:
        return summary["content_len"] == 0
    return False


def _stream_chunk_has_output(c) -> bool:
    try:
        d = c.model_dump()
    except Exception:
        return False
    for ch in d.get("choices") or []:
        delta = ch.get("delta") or {}
        if delta.get("content") or delta.get("tool_calls") or delta.get("reasoning_content"):
            return True
    return False


def _item_has_output(c) -> bool:
    item = getattr(c, "item", None)
    d = item.model_dump() if hasattr(item, "model_dump") else (item if isinstance(item, dict) else {})
    if d.get("type") != "message":
        return bool(d)  # function_call, reasoning, ... count as output
    return any((p or {}).get("text") or (p or {}).get("refusal") for p in d.get("content") or [])


def _norm_type(c) -> str | None:
    if isinstance(c, (bytes, str, dict)):
        return None
    t = getattr(c, "type", None)
    if t is None:
        return None
    return str(getattr(t, "value", t))


def _raw_text(c) -> str | None:
    if isinstance(c, bytes):
        return c.decode(errors="replace")
    return c if isinstance(c, str) else None


def _finish_reason(c):
    try:
        return next((ch.finish_reason for ch in c.choices if ch.finish_reason), None)
    except Exception:
        return None


def _messages_error(raw: str) -> bytes:
    """Replace the end of an empty native Messages stream with an Anthropic `error` event."""
    cut = min(
        (i for i in (raw.find("event: message_delta"), raw.find("event: message_stop")) if i >= 0), default=len(raw)
    )
    err = {
        "type": "error",
        "error": {"type": "keyconnect_empty_output", "message": "upstream returned no output items"},
    }
    return (raw[:cut] + "event: error\ndata: " + json.dumps(err) + "\n\n").encode()


def _failed_event(completed):
    """Turn a response.completed event with no output into a response.failed event (Responses dialect)."""
    from litellm.types.llms.openai import ResponseFailedEvent, ResponsesAPIResponse, ResponsesAPIStreamEvents

    resp = getattr(completed, "response", None)
    d = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp or {})
    d["status"] = "failed"
    d["error"] = {"code": "keyconnect_empty_output", "message": "upstream returned no output items"}
    # A plain dict is str()-ed by the proxy (observed: "data: {'type': ...}"), so yield the typed event.
    return ResponseFailedEvent(type=ResponsesAPIStreamEvents.RESPONSE_FAILED, response=ResponsesAPIResponse(**d))


probe = Probe()
