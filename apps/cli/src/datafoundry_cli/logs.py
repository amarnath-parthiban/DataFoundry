"""Structured events: stdlib logging records, as JSONL per invocation plus readable stderr.

See `.wayfinder/013-events-and-execution-ids.md`. Modules only call `logging.getLogger`.
"""

import contextvars
import json
import logging
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="")

RESERVED = frozenset({"timestamp", "severity", "event", "trace_id", "logger", "message"})
_RECORD_ATTRS = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "message",
    "asctime",
    "taskName",
}


class TraceFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.trace_id = trace_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    """A flat JSON object per record, with OpenTelemetry log-model names for reserved keys."""

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(
                timespec="milliseconds"
            ),
            "severity": record.levelname,
            "event": getattr(record, "event", None),
            "trace_id": getattr(record, "trace_id", ""),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key in _RECORD_ATTRS or key in ("event", "trace_id"):
                continue
            if key in RESERVED:
                raise ValueError(f"event field {key!r} collides with a reserved key")
            line[key] = value
        if record.exc_info:
            line["traceback"] = self.formatException(record.exc_info)
        return json.dumps(line, default=str, ensure_ascii=False)


class _FlushingFileHandler(logging.FileHandler):
    """Flushes every line, so a killed process leaves what it wrote."""

    def emit(self, record: logging.LogRecord) -> None:
        super().emit(record)
        self.flush()


def log_dir() -> Path:
    return Path(os.environ.get("DATAFOUNDRY_LOG_DIR") or Path.home() / ".datafoundry" / "logs")


@contextmanager
def configured(
    command: str, trace_id: str, *, verbose: bool, stderr: TextIO | None = None
) -> Iterator[Path]:
    """Install the handlers on the root logger for one invocation; yield the JSONL path."""
    directory = log_dir()
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = directory / f"{stamp}-{command.replace(' ', '-')}-{trace_id}.jsonl"

    file_handler = _FlushingFileHandler(path, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(JsonFormatter())
    console = logging.StreamHandler(stderr or sys.stderr)
    console.setLevel(logging.DEBUG if verbose else logging.INFO)
    console.setFormatter(logging.Formatter("%(levelname)s %(message)s"))

    root = logging.getLogger()
    previous_level = root.level
    handlers: list[logging.Handler] = [file_handler, console]
    for handler in handlers:
        handler.addFilter(TraceFilter())
        root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    # SQLAlchemy logs statements and their parameters at INFO: values must never be logged.
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
    token = trace_id_var.set(trace_id)
    try:
        yield path
    finally:
        trace_id_var.reset(token)
        for handler in handlers:
            root.removeHandler(handler)
            handler.close()
        root.setLevel(previous_level)
