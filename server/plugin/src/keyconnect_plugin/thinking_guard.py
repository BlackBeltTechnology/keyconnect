"""D2 guard: LiteLLM's /v1/messages handler retries a 400 for an invalid thinking block by stripping every
thinking block and the `thinking` param and re-sending (`BaseAnthropicMessagesConfig.
should_retry_anthropic_messages_on_http_error`). No setting turns that off, so the plugin answers False for
those errors: the client gets the provider's original 400 (origin provider). Other retry reasons (strict tools
under `drop_params`) keep LiteLLM's behaviour. Second documented LiteLLM internal touchpoint
(docs/research/litellm-extension-points.md); conformance 4.10 fails when it stops working.
"""

from typing import Any

from litellm.llms.anthropic.common_utils import is_anthropic_invalid_thinking_block_error
from litellm.llms.base_llm.anthropic_messages.transformation import BaseAnthropicMessagesConfig

ORIGINAL = BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error


def _keep_thinking(self: Any, e: Any, litellm_params: Any, request_body: object = None) -> bool:
    if e.response.status_code == 400 and is_anthropic_invalid_thinking_block_error(e.response.text):
        return False
    return ORIGINAL(self, e, litellm_params, request_body)


def install() -> None:
    BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error = _keep_thinking  # type: ignore[method-assign]


def installed() -> bool:
    return BaseAnthropicMessagesConfig.should_retry_anthropic_messages_on_http_error is _keep_thinking
