"""Structured JSONL logging, deterministic Evidence IDs, and exponential-backoff retries."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_evidence_id(url: str, extra: str = "") -> str:
    """Generate a deterministic EV-XXXXXXXX Evidence ID matching mcp_server/cache.py."""
    normalized = f"{url.strip().lower()}|{extra.strip().lower()}"
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:8].upper()
    return f"EV-{digest}"


class JsonlFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects for machine-readable run logs."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": utc_now_iso(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra_fields = getattr(record, "structured_data", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_run_logger(
    run_id: str,
    log_dir: Path | None = None,
    level: str = "INFO",
) -> tuple[logging.Logger, Path | None]:
    """Configure a logger emitting both readable console logs and structured JSONL logs."""
    logger = logging.getLogger(f"crewai_gtm.run.{run_id}")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False

    # Clear existing handlers if re-configured for the same run_id
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    )
    logger.addHandler(console_handler)

    jsonl_path: Path | None = None
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        jsonl_path = log_dir / "run_events.jsonl"
        file_handler = logging.FileHandler(jsonl_path, encoding="utf-8")
        file_handler.setFormatter(JsonlFormatter())
        logger.addHandler(file_handler)

    return logger, jsonl_path


def log_event(
    logger: logging.Logger,
    message: str,
    *,
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    """Emit a structured log record with attached key-value metadata."""
    logger.log(level, message, extra={"structured_data": fields})


def retry_sync_with_backoff[T](
    fn: Callable[[], T],
    *,
    operation: str,
    max_retries: int = 3,
    base_delay: float = 1.5,
    max_delay: float = 30.0,
    retry_exceptions: tuple[type[BaseException], ...] = (Exception,),
    logger: logging.Logger | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> T:
    """Execute a synchronous callable with exponential backoff and jitter."""
    active_logger = logger or logging.getLogger("crewai_gtm.retry")
    last_exc: BaseException | None = None

    for attempt in range(max_retries):
        try:
            return fn()
        except retry_exceptions as exc:
            last_exc = exc
            if attempt >= max_retries - 1:
                log_event(
                    active_logger,
                    f"Operation '{operation}' failed after {max_retries} attempts: {exc}",
                    level=logging.ERROR,
                    operation=operation,
                    attempt=attempt + 1,
                    max_retries=max_retries,
                    error=str(exc),
                )
                raise
            delay = min(max_delay, base_delay * (2**attempt) + random.uniform(0.1, 0.6))
            log_event(
                active_logger,
                f"Operation '{operation}' error (attempt {attempt + 1}/{max_retries}); retrying in {delay:.2f}s",
                level=logging.WARNING,
                operation=operation,
                attempt=attempt + 1,
                max_retries=max_retries,
                delay_seconds=round(delay, 3),
                error=str(exc),
            )
            sleep_fn(delay)

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Exhausted retries for operation '{operation}'")


async def retry_async_with_backoff[T](
    fn: Callable[[], Awaitable[T]],
    *,
    operation: str,
    max_retries: int = 3,
    base_delay: float = 1.5,
    max_delay: float = 30.0,
    retry_exceptions: tuple[type[BaseException], ...] = (Exception,),
    logger: logging.Logger | None = None,
    sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> T:
    """Execute an async callable with exponential backoff and jitter."""
    active_logger = logger or logging.getLogger("crewai_gtm.retry")
    last_exc: BaseException | None = None

    for attempt in range(max_retries):
        try:
            return await fn()
        except retry_exceptions as exc:
            last_exc = exc
            if attempt >= max_retries - 1:
                log_event(
                    active_logger,
                    f"Async operation '{operation}' failed after {max_retries} attempts: {exc}",
                    level=logging.ERROR,
                    operation=operation,
                    attempt=attempt + 1,
                    max_retries=max_retries,
                    error=str(exc),
                )
                raise
            delay = min(max_delay, base_delay * (2**attempt) + random.uniform(0.1, 0.6))
            log_event(
                active_logger,
                f"Async operation '{operation}' error (attempt {attempt + 1}/{max_retries}); retrying in {delay:.2f}s",
                level=logging.WARNING,
                operation=operation,
                attempt=attempt + 1,
                max_retries=max_retries,
                delay_seconds=round(delay, 3),
                error=str(exc),
            )
            await sleep_fn(delay)

    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Exhausted async retries for operation '{operation}'")
