"""Log scrubbing for keyconnect-api: no tokens, codes, keys or query values in any log line.

Installed once as a log-record factory, so it covers every logger (uvicorn access and error logs, app
loggers, libraries). Access-log lines keep the path and drop the query string; elsewhere bearer values,
JWTs, `sk-` keys, GitHub/Google/Copilot tokens and `name=value` secrets (tokens, codes, state, passwords,
signatures) are redacted.
"""

import logging
import re
from typing import Any

REDACTED = "[redacted]"
_PATTERNS = [
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1" + REDACTED),
    (re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"), REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{6,}"), "sk-" + REDACTED),
    # provider token formats (GitHub/Copilot, Google API keys and OAuth access tokens, Copilot session tokens)
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), REDACTED),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), REDACTED),
    (re.compile(r"\bya29\.[\w.-]+"), REDACTED),
    (re.compile(r"\btid=[^\s\"',}]+"), "tid=" + REDACTED),
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s/@]+@"), r"\1" + REDACTED + "@"),  # URL user:password@
    # join tokens in paths (group-administration "Invite link tokens are secrets"); link ids (uuids) stay readable
    (
        re.compile(r"(/join/|/api/web/invite-links/)(?![0-9a-fA-F]{8}-[0-9a-fA-F]{4}-)[A-Za-z0-9_-]{16,}"),
        r"\1" + REDACTED,
    ),
    (
        re.compile(
            r"(?i)\b((?:access_token|refresh_token|id_token|logout_token|client_secret|code_verifier|code|state|nonce"
            r"|password|secret|token|api_key|x-api-key|sig|signature|session_state)[\"']?\s*[=:]\s*[\"']?)"
            r"[^\s&\"',;}]+"
        ),
        r"\1" + REDACTED,
    ),
]


def scrub(text: str) -> str:
    for rx, repl in _PATTERNS:
        text = rx.sub(repl, text)
    return text


def _strip_query(path: Any) -> Any:
    return path.split("?", 1)[0] if isinstance(path, str) else path


def scrub_record(record: logging.LogRecord) -> None:
    if record.name == "uvicorn.access" and isinstance(record.args, tuple) and len(record.args) >= 3:
        # in place, one arg at a time: uvicorn's formatter unpacks all of them
        args = list(record.args)
        args[2] = _strip_query(args[2])
        record.args = tuple(scrub(a) if isinstance(a, str) else a for a in args)
    try:
        message = record.getMessage()
    except Exception:
        return
    clean = scrub(message)
    if clean != message:
        record.msg, record.args = clean, ()
    if record.exc_info and not record.exc_text:
        record.exc_text = scrub(logging.Formatter().formatException(record.exc_info))


_installed: dict[str, bool] = {"done": False}


def install() -> None:
    if _installed["done"]:
        return
    previous = logging.getLogRecordFactory()

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = previous(*args, **kwargs)
        scrub_record(record)
        return record

    logging.setLogRecordFactory(factory)
    _installed["done"] = True
