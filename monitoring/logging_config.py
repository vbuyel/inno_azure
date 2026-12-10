"""Centralized structured JSON logging with correlation context and rotating file sink."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from typing import Any

_LOG_CONTEXT: ContextVar[dict[str, Any] | None] = ContextVar("inno_azure_log_context", default=None)

_RESERVED_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON compatible with Azure Log Analytics."""

    def __init__(self, environment: str | None = None, service: str = "inno-azure") -> None:
        super().__init__()
        self.environment = environment or os.getenv("INNO_AZURE_ENV", "mock")
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "service": self.service,
            "environment": self.environment,
            "logger": record.name,
            "message": record.getMessage(),
        }

        ctx = _LOG_CONTEXT.get()
        if ctx:
            payload.update(ctx)

        extras = {
            k: v
            for k, v in record.__dict__.items()
            if k not in _RESERVED_RECORD_ATTRS and not k.startswith("_")
        }
        if extras:
            payload["extra"] = extras

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str, ensure_ascii=False)


@contextmanager
def log_context(**fields: Any) -> Iterator[None]:
    """Attach correlation metadata (run_id, pipeline_name, stage, etc.) to all nested logs."""
    current = _LOG_CONTEXT.get() or {}
    merged = {**current, **{k: v for k, v in fields.items() if v is not None}}
    token = _LOG_CONTEXT.set(merged)
    try:
        yield
    finally:
        _LOG_CONTEXT.reset(token)


def configure_logging(
    level: int | str = logging.INFO,
    log_file: str | Path | None = "logs/platform.jsonl",
    environment: str | None = None,
    service: str = "inno-azure",
    enable_console: bool = True,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 3,
    force: bool = True,
) -> logging.Logger:
    """Configure centralized JSON logging for console + rotating JSONL file sink."""
    root_logger = logging.getLogger("inno_azure")
    if isinstance(level, str):
        numeric_level = getattr(logging, level.upper(), logging.INFO)
    else:
        numeric_level = level
    root_logger.setLevel(numeric_level)
    root_logger.propagate = False

    if force:
        for handler in list(root_logger.handlers):
            handler.close()
            root_logger.removeHandler(handler)

    formatter = JsonLogFormatter(environment=environment, service=service)

    if enable_console:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(numeric_level)
        console_handler.setFormatter(formatter)
        root_logger.addHandler(console_handler)

    if log_file is not None:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            filename=log_path,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        file_handler.setLevel(numeric_level)
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)

    return root_logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the centralized `inno_azure` hierarchy."""
    if name.startswith("inno_azure.") or name == "inno_azure":
        return logging.getLogger(name)
    return logging.getLogger(f"inno_azure.{name}")
