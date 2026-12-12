"""Logging setup: readable lines in development, one JSON object per line in containers.

Application code only ever calls ``logging.getLogger(__name__)``; everything about the output is
decided here.

Every record carries the current request's id (``request_id``), set by the request middleware, so
all lines one request produced can be found together. Privacy: modules log ids, counts and
timings, never lease text, questions or answers (tested in test_logging.py).
"""

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Literal

from leaselens.core.config import LogLevel

LogFormat = Literal["text", "json"]

TEXT_FORMAT = "%(asctime)s %(levelname)-8s %(name)s [%(request_id)s]: %(message)s"

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

# Attributes every LogRecord has; anything else was passed via ``extra=`` and is emitted as a field.
_STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "request_id"}


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    """``{"ts", "level", "logger", "message", "request_id", ...extra fields, "exception"}``."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD and not key.startswith("_"):
                entry[key] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(level: LogLevel, log_format: LogFormat = "text") -> None:
    """Configure the root logger. Safe to call more than once (e.g. per test app)."""
    handler = logging.StreamHandler()
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(
        JsonFormatter() if log_format == "json" else logging.Formatter(TEXT_FORMAT)
    )
    logging.basicConfig(level=level, handlers=[handler], force=True)
    # Uvicorn installs its own plain-text handlers before the app exists; route its records
    # through ours so every line has one format (its access log is off: we log requests).
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
    # Uvicorn writes access lines whenever this logger has a handler; ours already logs requests.
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
