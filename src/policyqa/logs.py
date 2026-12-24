"""Structured logs: one JSON object per line, on stdout for the service.

Usage:
    from policyqa.logs import configure_logging, get_logger
    configure_logging()                      # a service: its logs are its output
    configure_logging("INFO", sys.stderr)    # a command: stdout is kept for the result
    log = get_logger(__name__)
    log.info("fetched", extra={"doc_id": "hipaa-privacy-summary", "bytes": 48213})

Anything passed in `extra` becomes a top-level field, so a log pipeline can filter on it.
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import TextIO

# Attributes every LogRecord has; whatever else is on a record came from `extra`.
_STANDARD = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        entry.update({k: v for k, v in record.__dict__.items() if k not in _STANDARD})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(level: str = "INFO", stream: TextIO | None = None) -> None:
    """Send every log line to `stream` (default stdout).

    Commands that print a result pass sys.stderr, so `... --json | jq` gets only the result.

    A level below INFO is for this project's code only: at DEBUG the Anthropic SDK logs whole
    requests, which hold the question and the passages.
    """
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    ours = logging.getLogger("policyqa")
    ours.setLevel(level)
    root.setLevel(max(ours.level, logging.INFO))


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
