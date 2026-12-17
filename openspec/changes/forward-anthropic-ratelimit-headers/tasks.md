# Tasks

TDD for every task: write its test first, see it fail, then implement.

- [x] 1.1 L1 wire test on the in-process fake: unified headers reach the client in Responses, Chat and Messages, streamed and not; no header for non-Anthropic. Then implement in the plugin. Done: `server/plugin/tests/unit/test_ratelimit_headers_wire.py` (17 cases) failed 6/17 before (hook returned None), all pass after `ratelimit_headers.forward` + `async_post_call_response_headers_hook`; `uv run pytest server/plugin` 607 passed; ruff clean. Design corrected: LiteLLM forwards the headers only as `llm_provider-*`, and has none on the answer for the streamed Responses bridge and non-streamed Messages (see design.md).
- [ ] 1.2 L2 conformance through the edge on the test stack.
- [ ] 1.3 Members docs note; `ops/docs-impact.py` exits 0.
