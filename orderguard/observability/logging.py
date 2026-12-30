"""Structured JSON logging via `structlog` with OTel trace context & PII redaction."""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog
from structlog.typing import EventDict, WrappedLogger

from orderguard.observability.pii_redactor import PIIRedactor, get_pii_redactor
from orderguard.observability.tracing import current_trace_ids


def _make_trace_context_processor() -> Any:
    def _processor(
        _logger: WrappedLogger, _method_name: str, event_dict: EventDict
    ) -> EventDict:
        trace_ids = current_trace_ids()
        if trace_ids:
            event_dict.setdefault("trace_id", trace_ids["trace_id"])
            event_dict.setdefault("span_id", trace_ids["span_id"])
        return event_dict

    return _processor


def _make_pii_redaction_processor(redactor: PIIRedactor) -> Any:
    def _processor(
        _logger: WrappedLogger, _method_name: str, event_dict: EventDict
    ) -> EventDict:
        redacted: EventDict = {}
        for key, value in event_dict.items():
            redacted[key] = redactor.redact_value(value, key_name=key)
        return redacted

    return _processor


def configure_logging(
    *,
    level: str = "INFO",
    redactor: PIIRedactor | None = None,
    processors_override: list[Any] | None = None,
) -> None:
    """Configure `structlog` to emit machine-parseable JSON records with active PII scrubbing."""
    active_redactor = redactor or get_pii_redactor()
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=numeric_level,
        force=True,
    )

    processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _make_trace_context_processor(),
        _make_pii_redaction_processor(active_redactor),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]
    if processors_override is not None:
        processors.extend(processors_override)
    else:
        processors.append(structlog.processors.JSONRenderer())

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str = "orderguard") -> structlog.typing.FilteringBoundLogger:
    """Return a structured logger bound with its component name."""
    logger: structlog.typing.FilteringBoundLogger = structlog.get_logger(component=name)
    return logger
