"""LiteLLM CustomLLM `kc_gemini_code_assist`: Google AI Pro subscriptions through the Code Assist API
(`cloudcode-pa`), which LiteLLM lacks (gateway-runtime "Custom provider only where LiteLLM lacks one").

Reuses LiteLLM's own Gemini translation (OpenAI params, request body, response and stream chunk parsing, so
thinking blocks and `thoughtSignature`s round-trip exactly as on LiteLLM's `gemini` provider) and changes
only the transport: `POST {api_base}/v1internal:generateContent` (or `:streamGenerateContent?alt=sse`) with
`Authorization: Bearer <api_key>` and body `{"model", "project", "request": <generateContent body>}`; every
answer (and SSE event) is `{"response": <generateContent answer>}`.

Deployment (WP-accounts): `model: kc_gemini_code_assist/<id>`, `custom_llm_provider: kc_gemini_code_assist`,
`api_base`, `api_key` = Google OAuth access token, `extra_body: {project: <Code Assist project>}`. Without
it the project comes from `:loadCodeAssist` (cached per token). Remote media URLs are not
inlined and Gemini context caching is not used; `extra_body.session_id` (the plugin sets it per conversation, change
prompt-caching-all-providers) goes out as `request.session_id`, which Code Assist's implicit cache keys on.
"""

import asyncio
import base64
import hashlib
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
from litellm.llms.custom_llm import CustomLLM, CustomLLMError
from litellm.llms.vertex_ai.gemini.transformation import transform_request_body
from litellm.llms.vertex_ai.gemini.vertex_and_google_ai_studio_gemini import (
    ModelResponseIterator,
    VertexGeminiConfig,
)
from litellm.types.utils import ModelResponse

PROVIDER = "kc_gemini_code_assist"
DEFAULT_BASE = "https://cloudcode-pa.googleapis.com"
LOAD_METADATA = {"ideType": "IDE_UNSPECIFIED", "platform": "PLATFORM_UNSPECIFIED", "pluginType": "GEMINI"}
TIMEOUT_S = 600.0
transport: httpx.AsyncBaseTransport | None = None  # test seam
_projects: dict[str, str] = {}  # sha256(token) -> project
_loop: asyncio.AbstractEventLoop | None = None  # the proxy's loop (`bind_loop`)
# LiteLLM's placeholder for a function call without a thought signature; never sent (no fabricated signature)
FABRICATED = base64.b64encode(b"skip_thought_signature_validator").decode()


def clear_projects() -> None:
    _projects.clear()


def openai_params(model: str) -> list[str]:
    """OpenAI params the provider takes (LiteLLM's Gemini list): LiteLLM checks a custom provider against OpenAI's
    list for the model id, which lacks `reasoning_effort` and `thinking` for Gemini ids; the plugin passes this as
    `allowed_openai_params` (unknown params are still refused, never dropped)."""
    return list(VertexGeminiConfig().get_supported_openai_params(model))


def _headers(api_key: str) -> dict[str, str]:
    return {"authorization": f"Bearer {api_key}", "content-type": "application/json"}


def _raise_for(r: httpx.Response, body: str) -> None:
    if r.status_code >= 400:
        raise CustomLLMError(status_code=r.status_code, message=body[:2000])


async def _project(c: httpx.AsyncClient, base: str, api_key: str, given: Any) -> str:
    if given:
        return str(given)
    h = hashlib.sha256(api_key.encode()).hexdigest()
    if h not in _projects:
        r = await c.post(
            f"{base}/v1internal:loadCodeAssist", json={"metadata": LOAD_METADATA}, headers=_headers(api_key)
        )
        _raise_for(r, r.text)
        project = r.json().get("cloudaicompanionProject")
        if isinstance(project, dict):
            project = project.get("id")
        if not project:
            raise CustomLLMError(status_code=403, message="Code Assist account has no project (onboarding missing)")
        _projects[h] = str(project)
    return _projects[h]


def bind_loop() -> None:
    """Records the running loop (the proxy's, at plugin start) so `astreaming`, which LiteLLM calls from its executor
    thread, can open the stream on it before LiteLLM's call returns (GEM-5)."""
    global _loop  # noqa: PLW0603 (one loop per process, set once at plugin start)
    _loop = asyncio.get_running_loop()


def _developer_as_system(messages: list, model: str) -> list:
    """LiteLLM's Gemini dialect turns `developer` into `system` (its provider configs do it before the transform);
    the custom provider path skips that step, so the provider runs the same conversion (GEM-1)."""
    return list(
        VertexGeminiConfig().translate_developer_role_to_system_role(
            messages, model=model, custom_llm_provider="gemini", api_base=None, model_info=None
        )
    )


def _thinking_runs(messages: list) -> list[list[dict]]:
    """The thinking blocks of each run of consecutive assistant messages (LiteLLM merges a run into one `model`
    content)."""
    runs: list[list[dict]] = []
    prev = False
    for m in messages:
        assistant = isinstance(m, dict) and m.get("role") == "assistant"
        if assistant:
            if not prev:
                runs.append([])
            runs[-1] += [
                b for b in m.get("thinking_blocks") or [] if isinstance(b, dict) and b.get("type") == "thinking"
            ]
        prev = assistant
    return runs


def _replay_thoughts(messages: list, body: dict) -> None:
    """Every replayed thinking block goes back as its own thought part with its own `thoughtSignature`, byte-exact
    and in order (LiteLLM's body merges them into one unsigned thought part and reads signatures only from
    `provider_specific_fields`); a signature LiteLLM fabricates for a function call is removed (GEM-3, D2)."""
    model_contents = [c for c in body.get("contents") or [] if c.get("role") == "model"]
    runs = _thinking_runs(messages)
    if len(runs) == len(model_contents):
        for content, blocks in zip(model_contents, runs, strict=True):
            if not any(b.get("signature") for b in blocks):
                continue
            parts = content["parts"]
            at = next((n for n, p in enumerate(parts) if p.get("thought")), 0)
            rest = [p for p in parts if not p.get("thought")]
            thoughts = [
                {
                    "text": b.get("thinking") or "",
                    "thought": True,
                    **({"thoughtSignature": b["signature"]} if b.get("signature") else {}),
                }
                for b in blocks
            ]
            content["parts"] = rest[:at] + thoughts + rest[at:]
    for content in model_contents:
        for part in content["parts"]:
            if part.get("thoughtSignature") == FABRICATED:
                del part["thoughtSignature"]


class _Thoughts:
    """Per stream: LiteLLM's Gemini stream parser puts a thought's signature only in `provider_specific_fields`; the
    `/v1/messages` adapter emits `signature_delta` only from `thinking_blocks` and opens a new thinking block when
    the block `index` changes. Each signed thought part gets its own index, so every signature stays on its own
    block (GEM-2, D2)."""

    def __init__(self) -> None:
        self.index = 0
        self.signed = False

    def mark(self, chunk: Any) -> None:
        for choice in chunk.choices or []:
            d = choice.delta
            if getattr(d, "thinking_blocks", None):
                continue
            sigs = (getattr(d, "provider_specific_fields", None) or {}).get("thought_signatures")
            text = getattr(d, "reasoning_content", None) or ""
            if sigs:
                d.thinking_blocks = [
                    {"type": "thinking", "thinking": text if n == 0 else "", "signature": s, "index": self.index + n}
                    for n, s in enumerate(sigs)
                ]
                self.index += len(sigs)
                self.signed = True
            elif text and self.signed:  # the next thought after a signed one: its own block
                d.thinking_blocks = [{"type": "thinking", "thinking": text, "signature": None, "index": self.index}]


def _stream_error(error: Any) -> CustomLLMError:
    code = error.get("code") if isinstance(error, dict) else None
    status = code if isinstance(code, int) and 400 <= code < 600 else 500
    return CustomLLMError(status_code=status, message=json.dumps({"error": error})[:2000])


class GeminiCodeAssist(CustomLLM):
    def _prepare(
        self, model: str, messages: list, optional_params: dict, litellm_params: dict | None
    ) -> tuple[dict, dict, Any]:
        params = dict(optional_params)
        params.pop("stream", None)
        params.pop("stream_options", None)
        extra = params.pop("extra_body", None) or {}
        project = extra.get("project")
        mapped = VertexGeminiConfig().map_openai_params(
            non_default_params=params, optional_params={}, model=model, drop_params=True
        )
        messages = _developer_as_system(messages, model)
        body = dict(transform_request_body(messages, model, mapped, "gemini", dict(litellm_params or {}), None))
        _replay_thoughts(messages, body)
        if extra.get("session_id"):
            body["session_id"] = str(extra["session_id"])  # implicit cache per session, as the Gemini CLI sends
        return body, mapped, project

    def _client(self, timeout: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport, timeout=timeout or TIMEOUT_S)

    async def acompletion(  # type: ignore[override]
        self,
        model: str,
        messages: list,
        api_base: str,
        custom_prompt_dict: dict,
        model_response: ModelResponse,
        print_verbose: Any,
        encoding: Any,
        api_key: Any,
        logging_obj: Any,
        optional_params: dict,
        acompletion: Any = None,
        litellm_params: dict | None = None,
        logger_fn: Any = None,
        headers: dict | None = None,
        timeout: Any = None,
        client: Any = None,
    ) -> ModelResponse:
        body, mapped, given = self._prepare(model, messages, optional_params, litellm_params)
        base = (api_base or DEFAULT_BASE).rstrip("/")
        async with self._client(timeout) as c:
            wrapped = {"model": model, "project": await _project(c, base, api_key, given), "request": body}
            r = await c.post(f"{base}/v1internal:generateContent", json=wrapped, headers=_headers(api_key))
            _raise_for(r, r.text)
        inner = httpx.Response(200, json=r.json().get("response") or {}, request=r.request, headers=r.headers)
        return VertexGeminiConfig().transform_response(
            model=model,
            raw_response=inner,
            model_response=model_response,
            logging_obj=logging_obj,
            request_data=body,
            messages=messages,
            optional_params=mapped,
            litellm_params=dict(litellm_params or {}),
            encoding=encoding,
        )

    async def _open(
        self, model: str, body: dict, given: Any, api_base: str, api_key: str, timeout: Any
    ) -> tuple[httpx.AsyncClient, httpx.Response]:
        """Sends the streamed request and checks its status; the open answer is read by `_events`."""
        base = (api_base or DEFAULT_BASE).rstrip("/")
        c = self._client(timeout)
        try:
            wrapped = {"model": model, "project": await _project(c, base, api_key, given), "request": body}
            url = f"{base}/v1internal:streamGenerateContent?alt=sse"
            r = await c.send(c.build_request("POST", url, json=wrapped, headers=_headers(api_key)), stream=True)
            if r.status_code >= 400:
                text = (await r.aread()).decode(errors="replace")
                await r.aclose()
                _raise_for(r, text)
            return c, r
        except BaseException:
            await c.aclose()
            raise

    def astreaming(  # type: ignore[override]
        self,
        model: str,
        messages: list,
        api_base: str,
        custom_prompt_dict: dict,
        model_response: ModelResponse,
        print_verbose: Any,
        encoding: Any,
        api_key: Any,
        logging_obj: Any,
        optional_params: dict,
        acompletion: Any = None,
        litellm_params: dict | None = None,
        logger_fn: Any = None,
        headers: dict | None = None,
        timeout: Any = None,
        client: Any = None,
    ) -> AsyncIterator[Any]:
        """LiteLLM calls this from its executor thread and returns the stream at once. The request is opened on the
        proxy's loop before that, so an error before the first chunk (429, 5xx) is raised by LiteLLM's call and the
        router fails over in every dialect; over `/v1/responses` nothing reads the first chunk early (GEM-5)."""
        body, _, given = self._prepare(model, messages, optional_params, litellm_params)
        opening = self._open(model, body, given, api_base, api_key, timeout)
        loop = _loop
        if loop is not None and loop.is_running() and not _on(loop):
            wait = timeout if isinstance(timeout, int | float) else TIMEOUT_S
            opened = asyncio.run_coroutine_threadsafe(opening, loop).result(timeout=wait)
            return self._events(opened, messages, logging_obj)
        return self._events(opening, messages, logging_obj)

    async def _events(self, opened: Any, messages: list, logging_obj: Any) -> AsyncIterator[Any]:
        c, r = await opened if asyncio.iscoroutine(opened) else opened
        try:
            parser = ModelResponseIterator(streaming_response=None, sync_stream=False, logging_obj=logging_obj)
            # as LiteLLM's Anthropic provider does: callbacks get the parser that sees every raw event, so the
            # plugin can refuse a part LiteLLM's parser drops ("Output items never omitted")
            logging_obj.post_call(input=messages, api_key="", original_response=parser)
            thoughts = _Thoughts()
            finished = False
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = json.loads(line[5:].strip())
                if "error" in payload and "response" not in payload:
                    raise _stream_error(payload["error"])  # provider error event mid-stream (GEM-4)
                event = payload.get("response") or {}
                ended = any(cand.get("finishReason") for cand in event.get("candidates") or [])
                finished = finished or ended
                chunk = parser.chunk_parser(event)
                if chunk is None:
                    continue
                if chunk.choices and not ended:
                    # the parser reports "stop" on every chunk; LiteLLM's wrapper would then drop a
                    # reasoning-only chunk as a content-free finish (thinking lost, D2)
                    chunk.choices[0].finish_reason = None
                thoughts.mark(chunk)
                yield chunk
            if not finished:  # connection ended before the provider finished: never a complete reply (GEM-4)
                raise CustomLLMError(
                    status_code=502, message="Code Assist stream ended without a finishReason (cut off)"
                )
        finally:
            await r.aclose()
            await c.aclose()


def _on(loop: asyncio.AbstractEventLoop) -> bool:
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False


handler = GeminiCodeAssist()  # litellm_settings.custom_provider_map (ops/litellm/config.yaml)
