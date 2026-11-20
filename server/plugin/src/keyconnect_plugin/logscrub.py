"""Provider error text never reaches a log line inside LiteLLM (web-security "Logs contain no content or secrets").

A provider's error body may echo the prompt; LiteLLM logs it in the exception message and the stacktrace. A log
record factory (every logger, every handler, also ones attached later; records are never dropped) replaces the
text after `<Name>Exception - ` / `Error code: NNN - ` up to the next blank line with a placeholder, in the
message and in a precomputed `exc_text` (LiteLLM's JsonFormatter and the stdlib formatters use it). Provider token
formats (GitHub `gh[pousr]_`, Google `AIza` / `ya29.`, Copilot `tid=`) are redacted too, as in keyconnect-api's
logscrub (security review 14.2 L1). WP-websec.
"""

import logging
import re
import traceback
from typing import Any

REDACTED = "[provider message redacted]"
_PROVIDER_TEXT = re.compile(r"(\b\w*Exception - |Error code: \d{3} - )[^\n]*(?:\n(?!\n)[^\n]*)*")
TOKEN_REDACTED = "[redacted]"
_TOKENS = re.compile(
    r"\bgh[pousr]_[A-Za-z0-9]{20,}|\bAIza[0-9A-Za-z_-]{30,}|\bya29\.[\w.-]+|\b(?P<tid>tid=)[^\s\"',}]+"
    r"|\bsk-[A-Za-z0-9][A-Za-z0-9_-]{15,}|\b(?P<bearer>[Bb]earer )[A-Za-z0-9._~+/=-]{8,}"
)


def _token(m: re.Match[str]) -> str:
    return (m.group("tid") or m.group("bearer") or "") + TOKEN_REDACTED


def secrets(text: str) -> str:
    """Only the token formats redacted (provider error text kept): the provider message passed to the client and
    logged for operators on a refusal (Anthropic `sk-ant-*`, OpenAI `sk-*`, Bearer values and the formats above)."""
    return _TOKENS.sub(_token, text)


def scrub(text: str) -> str:
    return _TOKENS.sub(_token, _PROVIDER_TEXT.sub(lambda m: m.group(1) + REDACTED, text))


def _scrub_record(record: logging.LogRecord) -> logging.LogRecord:
    try:
        message = record.getMessage()
    except Exception:  # broken args: leave the record to logging's own error path
        return record
    clean = scrub(message)
    if clean != message:
        record.msg, record.args = clean, ()
    if record.exc_info and record.exc_info[0] is not None:
        record.exc_text = scrub("".join(traceback.format_exception(*record.exc_info)).rstrip("\n"))
    return record


def install() -> None:
    """Idempotent: wraps the current log record factory once."""
    previous = logging.getLogRecordFactory()
    if getattr(previous, "_keyconnect_scrub", False):
        return

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        return _scrub_record(previous(*args, **kwargs))

    factory._keyconnect_scrub = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(factory)
