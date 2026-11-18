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
inlined and Gemini context caching is not used.
"""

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


def _carry_signatures(messages: list) -> list:
    """LiteLLM's Gemini body reads replayed signatures only from `provider_specific_fields.thought_signatures`;
    the Anthropic `/v1/messages` adapter hands them over as `thinking_blocks[].signature`. Copy them across so a
    Claude Code turn sends the same `thoughtSignature` back (D2)."""
    out = []
    for m in messages:
        if isinstance(m, dict) and m.get("role") == "assistant" and m.get("thinking_blocks"):
            psf = dict(m.get("provider_specific_fields") or {})
            sigs = [b["signature"] for b in m["thinking_blocks"] if isinstance(b, dict) and b.get("signature")]
            if sigs and not psf.get("thought_signatures"):
                out.append({**m, "provider_specific_fields": {**psf, "thought_signatures": sigs}})
                continue
        out.append(m)
    return out


def _stream_signatures(chunk: Any) -> None:
    """LiteLLM's Gemini stream parser puts a thought's signature only in `provider_specific_fields`; the
    `/v1/messages` adapter emits `signature_delta` only from `thinking_blocks`. Mirror it there (D2)."""
    for choice in chunk.choices or []:
        d = choice.delta
        sigs = (getattr(d, "provider_specific_fields", None) or {}).get("thought_signatures")
        if sigs and not getattr(d, "thinking_blocks", None):
            text = getattr(d, "reasoning_content", None) or ""
            d.thinking_blocks = [{"type": "thinking", "thinking": text, "signature": s} for s in sigs]


class GeminiCodeAssist(CustomLLM):
    def _prepare(
        self, model: str, messages: list, optional_params: dict, litellm_params: dict | None
    ) -> tuple[dict, dict, Any]:
        params = dict(optional_params)
        params.pop("stream", None)
        params.pop("stream_options", None)
        project = (params.pop("extra_body", None) or {}).get("project")
        mapped = VertexGeminiConfig().map_openai_params(
            non_default_params=params, optional_params={}, model=model, drop_params=True
        )
        body = transform_request_body(
            _carry_signatures(messages), model, mapped, "gemini", dict(litellm_params or {}), None
        )
        return dict(body), mapped, project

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

    async def astreaming(  # type: ignore[override]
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
        body, _, given = self._prepare(model, messages, optional_params, litellm_params)
        base = (api_base or DEFAULT_BASE).rstrip("/")
        async with self._client(timeout) as c:
            wrapped = {"model": model, "project": await _project(c, base, api_key, given), "request": body}
            url = f"{base}/v1internal:streamGenerateContent?alt=sse"
            async with c.stream("POST", url, json=wrapped, headers=_headers(api_key)) as r:
                if r.status_code >= 400:
                    _raise_for(r, (await r.aread()).decode(errors="replace"))
                parser = ModelResponseIterator(streaming_response=None, sync_stream=False, logging_obj=logging_obj)
                # as LiteLLM's Anthropic provider does: callbacks get the parser that sees every raw event, so the
                # plugin can refuse a part LiteLLM's parser drops ("Output items never omitted")
                logging_obj.post_call(input=messages, api_key="", original_response=parser)
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    event = json.loads(line[5:].strip()).get("response") or {}
                    chunk = parser.chunk_parser(event)
                    if chunk is None:
                        continue
                    if chunk.choices and not any(c.get("finishReason") for c in event.get("candidates") or []):
                        # the parser reports "stop" on every chunk; LiteLLM's wrapper would then drop a
                        # reasoning-only chunk as a content-free finish (thinking lost, D2)
                        chunk.choices[0].finish_reason = None
                    _stream_signatures(chunk)
                    yield chunk


handler = GeminiCodeAssist()  # litellm_settings.custom_provider_map (ops/litellm/config.yaml)
