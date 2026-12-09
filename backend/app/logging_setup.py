"""Logging: readable lines locally, JSON lines in containers (APP_ENV != local)."""

from __future__ import annotations

import json
import logging
import os
import re
import sys

_SECRET = re.compile(r"(?i)(bearer\s+|token[=:]\s*|ghp_|github_pat_)[A-Za-z0-9_\-\.]+")


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return _SECRET.sub(r"\1[redacted]", super().format(record))


class JsonFormatter(RedactingFormatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return _SECRET.sub(r"\1[redacted]", json.dumps(payload))


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    if os.getenv("APP_ENV", "local") in {"local", "test"}:
        handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    else:
        handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("kubernetes").setLevel(logging.WARNING)
