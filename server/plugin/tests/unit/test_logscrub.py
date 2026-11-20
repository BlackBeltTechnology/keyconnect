"""Provider error text (which may echo the prompt) never reaches a log line from inside LiteLLM (E165, task 3.57;
WP-websec, parent-approved file in the plugin)."""

import io
import json
import logging

import pytest
from keyconnect_plugin import logscrub

MARKER = "MARKER-7f3c"


class ProviderError(Exception):
    pass


def provider_failure() -> BaseException:
    try:
        try:
            raise ProviderError(f"Error code: 400 - {{'error': {{'message': 'bad request: say {MARKER}'}}}}")
        except ProviderError as e:
            raise RuntimeError(
                f"litellm.BadRequestError: OpenAIException - bad request: say {MARKER}\n"
                f"more echoed text {MARKER}\n\nLiteLLM: model group 'g' failed"
            ) from e
    except RuntimeError as e:
        return e


@pytest.fixture
def capture():
    logscrub.install()
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)  # attached after install: still covered
    handler.setFormatter(logging.Formatter("%(name)s %(message)s"))
    log = logging.getLogger("LiteLLM Proxy")
    log.addHandler(handler)
    log.setLevel(logging.DEBUG)
    yield log, buf
    log.removeHandler(handler)


def test_provider_text_is_redacted_from_message_and_stacktrace(capture):
    log, buf = capture
    err = provider_failure()
    log.error("_handle_llm_api_exception(): Exception occured - litellm_call_id=c1 - %s", err, exc_info=err)
    out = buf.getvalue()
    assert MARKER not in out
    assert "litellm_call_id=c1" in out and "OpenAIException - [provider message redacted]" in out
    assert "Error code: 400 - [provider message redacted]" in out and "RuntimeError" in out
    assert "LiteLLM: model group 'g' failed" in out  # text after the provider message is kept


def test_json_formatter_reads_the_scrubbed_exc_text(capture):
    log, _buf = capture
    seen: list[dict] = []

    class Json(logging.Formatter):  # LiteLLM's JsonFormatter: `record.exc_text or self.formatException(...)`
        def format(self, record):
            seen.append({"message": record.getMessage(), "stacktrace": record.exc_text or ""})
            return json.dumps(seen[-1])

    log.handlers[-1].setFormatter(Json())
    err = provider_failure()
    log.error("acompletion(model=m) Exception %s", err, exc_info=err)
    assert seen and MARKER not in json.dumps(seen) and seen[0]["stacktrace"]


def test_records_are_never_dropped_and_other_lines_unchanged(capture):
    log, buf = capture
    log.info("routed %s to %s", "req-1", "acct-9")
    log.warning("quota at %d%%", 80)
    out = buf.getvalue().splitlines()
    assert out == ["LiteLLM Proxy routed req-1 to acct-9", "LiteLLM Proxy quota at 80%"]


def test_install_is_idempotent():
    logscrub.install()
    factory = logging.getLogRecordFactory()
    logscrub.install()
    assert logging.getLogRecordFactory() is factory


@pytest.mark.parametrize(
    ("line", "secret"),
    [
        ("github token ghu_ABCDEFabcdef0123456789xyz refused", "ghu_ABCDEF"),
        ("copilot gho_ABCDEFabcdef0123456789xyz", "gho_ABCDEF"),
        ("gemini AIzaSyABCDEFabcdef0123456789abcdef01234 rejected", "AIzaSy"),
        ("google ya29.a0ABCDEF-abcdef_0123456789 expired", "ya29.a0"),
        ('{"detail": "bad api_key tid=abcdef0123456789;exp=1700000000;sku=x:deadbeefcafe"}', "abcdef0123456789"),
        ("claude sk-ant-oat01-AbCdEfGhIjKlMnOp refused", "AbCdEfGhIjKlMnOp"),
        ("openai sk-proj-AbCdEfGhIjKlMnOpQr refused", "AbCdEfGhIjKlMnOpQr"),
        ("header Authorization: Bearer eyJhbGciOi.abc.def", "eyJhbGciOi"),
    ],
)
def test_provider_token_formats_are_redacted(capture, line, secret):
    # security review 14.2 L1 (plugin half): the token formats WP-websec's api logscrub redacts, inside LiteLLM
    log, buf = capture
    log.warning("upstream said: %s", line)
    out = buf.getvalue()
    assert secret not in out and logscrub.TOKEN_REDACTED in out, out
    assert secret not in logscrub.secrets(line)


def test_secrets_keeps_the_provider_text():
    # the refusal message passed to the client and logged for operators keeps its words, only tokens go
    assert logscrub.secrets("AnthropicException - Error") == "AnthropicException - Error"
    assert logscrub.secrets("rate limited for sk-ant-api03-AbCdEfGhIjKlMnOp") == "rate limited for [redacted]"
