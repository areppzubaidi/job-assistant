import json
import logging
import sys
from datetime import UTC, datetime

_EXTRA = ("request_id", "method", "path", "status", "duration_ms")


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Request bodies, headers and query strings are never logged."""

    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in _EXTRA:
            if hasattr(record, key):
                data[key] = getattr(record, key)
        if record.exc_info and record.exc_info[0]:
            data["error_type"] = record.exc_info[0].__name__  # type only, never the message
        return json.dumps(data, default=str)


def configure_logging() -> None:
    root = logging.getLogger()
    if any(getattr(h, "_job_assistant", False) for h in root.handlers):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler._job_assistant = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(logging.INFO)
