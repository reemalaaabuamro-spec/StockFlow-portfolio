"""Masks passwords and tokens in everything the application logs, whoever logs it.

A second line of defence: the code does not log them on purpose, but an exception text, a URL or a
library message might carry one. Installed by importing this module (app.db does).
"""

import logging
import re
import traceback

_PATTERNS = [
    (re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]*"), "***"),  # a signed token, wherever it stands
    (re.compile(r"(?i)(bearer\s+)[^\s\"',]+"), r"\1***"),
    # password=..., "payment_token": "...", ?access_token=...
    (re.compile(r"(?i)((?:password|passwd|secret|token|signature)[\w-]*[\"']?\s*[=:]\s*[\"']?)[^\s\"'&,}]+"), r"\1***"),
    # PostgreSQL quotes the row or key in a second line of its error. It may be several lines long.
    (re.compile(r"(\bDETAIL:\s*).+?(?=\n(?:HINT|CONTEXT|LOCATION|QUERY):|\n\[SQL|\n\s*\n|\Z)", re.DOTALL), r"\1***"),
    (re.compile(r"(://[^/\s:@]+:)[^@\s]+(@)"), r"\1***\2"),  # the password of a database URL
]


def redact(value: str) -> str:
    for pattern, replacement in _PATTERNS:
        value = pattern.sub(replacement, value)
    return value


_make_record = logging.getLogRecordFactory()


def _safe_record(*args, **kwargs):
    record = _make_record(*args, **kwargs)
    if record.name == "uvicorn.access":  # its formatter needs the arguments one by one
        record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
    else:
        try:
            message = record.getMessage()
        except Exception:  # a broken log call: let logging report it as usual
            return record
        if (safe := redact(message)) != message:
            record.msg, record.args = safe, ()
    if record.exc_info and record.exc_info[0] is not None:
        # Formatters print exc_text when it is already there.
        record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)).rstrip())
    return record


logging.setLogRecordFactory(_safe_record)
