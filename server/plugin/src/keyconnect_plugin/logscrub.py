"""Provider error text never reaches a log line inside LiteLLM (web-security "Logs contain no content or secrets").

A provider's error body may echo the prompt; LiteLLM logs it in the exception message and the stacktrace. A log
record factory (every logger, every handler, also ones attached later; records are never dropped) replaces the
text after `<Name>Exception - ` / `Error code: NNN - ` up to the next blank line with a placeholder, in the
message and in a precomputed `exc_text` (LiteLLM's JsonFormatter and the stdlib formatters use it). WP-websec.
"""

import logging
import re
import traceback
from typing import Any

REDACTED = "[provider message redacted]"
_PROVIDER_TEXT = re.compile(r"(\b\w*Exception - |Error code: \d{3} - )[^\n]*(?:\n(?!\n)[^\n]*)*")


def scrub(text: str) -> str:
    return _PROVIDER_TEXT.sub(lambda m: m.group(1) + REDACTED, text)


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
