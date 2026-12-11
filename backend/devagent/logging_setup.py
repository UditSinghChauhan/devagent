"""Structured (JSON Lines) logging for DevAgent.

Every log record is a single JSON object carrying at least:

``run_id``      correlation key tying the record to one run
``timestamp``   ISO-8601 UTC instant
``module``      logger name, normally the emitting module's ``__name__``
``event``       short machine-readable event name, e.g. ``"run.started"``

Arbitrary extra fields may be attached per call and are merged into the same
object, which keeps run logs greppable and machine-analysable for the
evaluation work in later milestones.

Records go to stdout, and -- when a run directory is configured -- are also
appended to ``runs/<run_id>/log.jsonl``.

This module is provider-agnostic on purpose: no LLM-specific logging (prompts,
token accounting, cost) is implemented here yet.
"""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional, TextIO

from devagent.utils.ids import new_run_id

__all__ = [
    "JsonLogFormatter",
    "StructuredLogger",
    "LoggingContext",
    "configure_logging",
    "get_logger",
    "current_run_id",
    "reset_logging",
    "RUN_LOG_FILENAME",
]

RUN_LOG_FILENAME = "log.jsonl"

_HANDLER_TAG = "devagent_handler"
_FIELDS_ATTR = "devagent_fields"
_EVENT_ATTR = "devagent_event"
_ROOT_LOGGER_NAME = "devagent"

#: Attributes present on every stdlib LogRecord; anything else is user data.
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
        "message",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
        _FIELDS_ATTR,
        _EVENT_ATTR,
    }
)

_current_run_id: Optional[str] = None


def current_run_id() -> Optional[str]:
    """Run id bound by the most recent :func:`configure_logging` call, if any."""
    return _current_run_id


class JsonLogFormatter(logging.Formatter):
    """Render a :class:`logging.LogRecord` as one line of JSON.

    Unserialisable values are coerced with ``repr`` rather than raising, so a
    bad log call can never take down the caller.
    """

    def __init__(self, run_id: str) -> None:
        super().__init__()
        self.run_id = run_id

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "run_id": getattr(record, "run_id", self.run_id),
            "level": record.levelname,
            "module": record.name,
            "event": getattr(record, _EVENT_ATTR, None) or record.getMessage(),
        }

        message = record.getMessage()
        if message and message != payload["event"]:
            payload["message"] = message

        # Structured fields passed through StructuredLogger.
        payload.update(getattr(record, _FIELDS_ATTR, {}) or {})

        # Fields passed through the stdlib `extra=` escape hatch.
        for key, value in record.__dict__.items():
            if key not in _RESERVED_RECORD_ATTRS and key not in payload:
                payload[key] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = self.formatStack(record.stack_info)

        return json.dumps(payload, default=repr, ensure_ascii=False)


class StructuredLogger:
    """Thin wrapper enforcing the ``event`` + arbitrary-fields calling style.

    ``log.info("run.started", task_id="t-1", attempt=2)`` instead of building
    format strings, so downstream analysis never has to parse prose.
    """

    __slots__ = ("_logger",)

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger

    @property
    def name(self) -> str:
        return self._logger.name

    @property
    def stdlib_logger(self) -> logging.Logger:
        """Escape hatch for code that needs the raw stdlib logger."""
        return self._logger

    def log(self, level: int, event: str, /, **fields: Any) -> None:
        if not self._logger.isEnabledFor(level):
            return
        exc_info = fields.pop("exc_info", None)
        self._logger.log(
            level,
            event,
            exc_info=exc_info,
            extra={_EVENT_ATTR: event, _FIELDS_ATTR: fields},
        )

    def debug(self, event: str, /, **fields: Any) -> None:
        self.log(logging.DEBUG, event, **fields)

    def info(self, event: str, /, **fields: Any) -> None:
        self.log(logging.INFO, event, **fields)

    def warning(self, event: str, /, **fields: Any) -> None:
        self.log(logging.WARNING, event, **fields)

    def error(self, event: str, /, **fields: Any) -> None:
        self.log(logging.ERROR, event, **fields)

    def exception(self, event: str, /, **fields: Any) -> None:
        fields.setdefault("exc_info", True)
        self.log(logging.ERROR, event, **fields)

    def critical(self, event: str, /, **fields: Any) -> None:
        self.log(logging.CRITICAL, event, **fields)


class _RunIdFilter(logging.Filter):
    """Stamp the active run id onto records that do not already carry one."""

    def __init__(self, run_id: str) -> None:
        super().__init__()
        self.run_id = run_id

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "run_id"):
            record.run_id = self.run_id
        return True


@dataclass(frozen=True)
class LoggingContext:
    """What :func:`configure_logging` set up, returned for inspection and cleanup."""

    run_id: str
    level: int
    log_path: Optional[Path] = None
    handlers: tuple[logging.Handler, ...] = field(default=(), repr=False)

    def get_logger(self, name: str) -> StructuredLogger:
        return get_logger(name)


def _devagent_handlers(logger: logging.Logger) -> Iterable[logging.Handler]:
    return [h for h in logger.handlers if getattr(h, _HANDLER_TAG, False)]


def reset_logging() -> None:
    """Detach and close DevAgent's handlers. Safe to call repeatedly."""
    global _current_run_id
    logger = logging.getLogger(_ROOT_LOGGER_NAME)
    for handler in _devagent_handlers(logger):
        logger.removeHandler(handler)
        handler.close()
    logger.filters = [f for f in logger.filters if not isinstance(f, _RunIdFilter)]
    _current_run_id = None


def configure_logging(
    *,
    run_id: Optional[str] = None,
    level: int | str = "INFO",
    run_dir: Optional[Path | str] = None,
    write_run_file: bool = True,
    stream: Optional[TextIO] = None,
) -> LoggingContext:
    """Install JSON logging for the ``devagent`` logger tree.

    Args:
        run_id: Correlation id for this run. Generated when omitted.
        level: Threshold as a level name or numeric level.
        run_dir: Parent directory for run artifacts. When given (and
            ``write_run_file`` is set) records are also appended to
            ``<run_dir>/<run_id>/log.jsonl``.
        write_run_file: Set False to log to the stream only.
        stream: Destination stream. Defaults to ``sys.stdout``.

    Returns:
        The :class:`LoggingContext` describing the installed configuration.

    Calling this again replaces DevAgent's previous handlers, so repeated
    configuration never duplicates records.
    """
    global _current_run_id

    reset_logging()

    resolved_run_id = run_id or new_run_id()
    numeric_level = logging.getLevelName(level.strip().upper()) if isinstance(level, str) else level
    if not isinstance(numeric_level, int):
        raise ValueError(f"Unknown log level: {level!r}")

    logger = logging.getLogger(_ROOT_LOGGER_NAME)
    logger.setLevel(numeric_level)
    # DevAgent owns its formatting; do not re-emit through the root logger.
    logger.propagate = False
    logger.addFilter(_RunIdFilter(resolved_run_id))

    formatter = JsonLogFormatter(resolved_run_id)
    handlers: list[logging.Handler] = []

    stream_handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    stream_handler.setFormatter(formatter)
    handlers.append(stream_handler)

    log_path: Optional[Path] = None
    if write_run_file and run_dir is not None:
        run_path = Path(run_dir) / resolved_run_id
        run_path.mkdir(parents=True, exist_ok=True)
        log_path = run_path / RUN_LOG_FILENAME
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        handlers.append(file_handler)

    for handler in handlers:
        handler.setLevel(numeric_level)
        setattr(handler, _HANDLER_TAG, True)
        logger.addHandler(handler)

    _current_run_id = resolved_run_id
    return LoggingContext(
        run_id=resolved_run_id,
        level=numeric_level,
        log_path=log_path,
        handlers=tuple(handlers),
    )


def get_logger(name: str = _ROOT_LOGGER_NAME) -> StructuredLogger:
    """Return a :class:`StructuredLogger` under the ``devagent`` tree.

    Names outside the tree are re-parented so a single
    :func:`configure_logging` call governs the whole application.
    """
    if name != _ROOT_LOGGER_NAME and not name.startswith(f"{_ROOT_LOGGER_NAME}."):
        name = f"{_ROOT_LOGGER_NAME}.{name}"
    return StructuredLogger(logging.getLogger(name))
