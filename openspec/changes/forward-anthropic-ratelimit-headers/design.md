## Context

Verified against the installed LiteLLM 1.109.1 (L1 probe on the in-process fake, every dialect, streamed and not):

- LiteLLM keeps an upstream's response headers as `llm_provider-<name>` in the answer's
  `_hidden_params["additional_headers"]`, and the proxy sends them to the client only under that prefix. pi reads
  the unprefixed `anthropic-ratelimit-unified-*`, so it sees nothing. The headers are not dropped by the edge.
- Where the headers are, per path:
  - Chat Completions (streamed and not), Responses (not streamed), streamed `/v1/messages`: the answer's hidden
    params.
  - Streamed Responses bridge (`LiteLLMCompletionStreamingIterator`, pi's usual path for Claude): empty on the
    iterator; present on its inner `litellm_custom_stream_wrapper`. Through the proxy the Router wraps it in
    `FallbackResponsesStreamWrapper` (hidden params copied while still empty; the source is `_billing_source`, the
    fallback's after a mid-stream hop). Found on the test stack, then reproduced at L1 with a `Router`.
  - Non-streamed `/v1/messages`: the answer is a plain dict without them. LiteLLM's Messages handler writes the raw
    headers to the request's logging object (`model_call_details["response_headers"]`, per attempt).
- The proxy calls `CustomLogger.async_post_call_response_headers_hook(data, user_api_key_dict, response, ...)` on
  success, streamed (before the first chunk) and not, and merges the returned dict into the response headers. It is
  a public hook; `data["litellm_logging_obj"]` is the request's logging object.

## Decisions

- Implement `async_post_call_response_headers_hook` on the handler; the logic lives in a new module
  `ratelimit_headers.py` (`forward(data, response)`), so `hooks.py` only gains the one-line hook.
- Copy only `anthropic-ratelimit-unified-*` (prefix allowlist), unprefixed, values unchanged. Lookup order: answer's
  hidden params, the Router wrapper's `_billing_source`, its inner stream wrapper, then the logging object.
- The logging object is trusted only for a dict answer and when the attempt that answered was Anthropic
  (`model_call_details["custom_llm_provider"] == "anthropic"`): a failed Anthropic attempt before a failover could
  otherwise leave another account's headers there.
- Hidden params are per answer, so they always describe the account that served. Non-Anthropic upstreams send no
  such headers, so nothing is added for them.
- Failure answers (429 etc.) are out of scope: the hook returns nothing when there is no answer.

## Risks

- Header names change upstream: the allowlist is a prefix.
- The inner stream wrapper attribute and the logging-object field are LiteLLM internals: listed in
  `docs/architecture.md` section 5; the L1 wire test fails on a bump that moves them.
