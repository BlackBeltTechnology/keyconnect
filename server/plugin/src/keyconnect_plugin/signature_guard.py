"""D2 guard (GEM-6, faux suite): LiteLLM's `/v1/messages` adapter opens a thinking block with the chunk's signature
in `content_block_start` and sends the same signature again as `signature_delta`
(`LiteLLMAnthropicMessagesAdapter.translate_streaming_openai_chunk_to_anthropic_content_block`). A thought that
opens with its signature (a signed Gemini thought part with empty text) reaches the client with the signature
doubled. The plugin opens every thinking block with signature "" as Anthropic's own streams do; the signature still
arrives once, in `signature_delta`. Internal touchpoint (docs/architecture.md section 5).
"""

from typing import Any

from litellm.llms.anthropic.messages.adapters.transformation import LiteLLMAnthropicMessagesAdapter

ORIGINAL = LiteLLMAnthropicMessagesAdapter.translate_streaming_openai_chunk_to_anthropic_content_block


def _start_unsigned(self: Any, choices: Any) -> Any:
    block_type, block = ORIGINAL(self, choices)
    if block_type == "thinking" and block.get("signature"):
        return block_type, {**block, "signature": ""}
    return block_type, block


def install() -> None:
    cls = LiteLLMAnthropicMessagesAdapter
    cls.translate_streaming_openai_chunk_to_anthropic_content_block = _start_unsigned  # type: ignore[method-assign]
    cls._translate_streaming_openai_chunk_to_anthropic_content_block = _start_unsigned  # type: ignore[method-assign]


def installed() -> bool:
    return (
        LiteLLMAnthropicMessagesAdapter.translate_streaming_openai_chunk_to_anthropic_content_block is _start_unsigned
    )
