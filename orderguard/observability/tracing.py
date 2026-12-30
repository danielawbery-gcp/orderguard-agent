"""OpenTelemetry distributed tracing linking request, agent, tool, and memory spans."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import Span, Status, StatusCode, Tracer

_PROVIDER: TracerProvider | None = None


def configure_tracing(
    *,
    service_name: str = "orderguard-agent",
    otlp_endpoint: str = "",
    enable_cloud_trace: bool = False,
    gcp_project_id: str = "",
    exporter: SpanExporter | None = None,
) -> TracerProvider:
    """Configure an OpenTelemetry `TracerProvider` with appropriate span exporters.

    Supports:
    - Custom injected `SpanExporter` (e.g., `InMemorySpanExporter` in unit tests).
    - OTLP HTTP/gRPC exporter when `OTEL_EXPORTER_OTLP_ENDPOINT` is configured.
    - Google Cloud Trace export metadata when `ENABLE_CLOUD_TRACE=true`.
    """
    global _PROVIDER
    resource = Resource.create(
        {
            "service.name": service_name,
            "service.namespace": "orderguard",
            "cloud.provider": "gcp" if gcp_project_id else "local",
        }
    )
    provider = TracerProvider(resource=resource)

    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint)))
    elif enable_cloud_trace and gcp_project_id:
        # Cloud Trace OTLP ingestion endpoint (telemetry.googleapis.com) or GCP exporter.
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(endpoint="https://telemetry.googleapis.com/v1/traces")
            )
        )

    _PROVIDER = provider
    with suppress(Exception):
        trace.set_tracer_provider(provider)
    return provider


def get_tracer(name: str = "orderguard") -> Tracer:
    """Return an OpenTelemetry tracer bound to the active or configured provider."""
    if _PROVIDER is not None:
        return _PROVIDER.get_tracer(name)
    return trace.get_tracer(name)


def current_trace_ids() -> dict[str, str]:
    """Return active W3C `trace_id` and `span_id` hex strings for log correlation."""
    span = trace.get_current_span()
    ctx = span.get_span_context() if span is not None else None
    if ctx is None or not ctx.is_valid:
        return {}
    return {
        "trace_id": f"{ctx.trace_id:032x}",
        "span_id": f"{ctx.span_id:016x}",
    }


@contextmanager
def traced_span(
    name: str,
    *,
    attributes: dict[str, Any] | None = None,
    tracer_name: str = "orderguard",
) -> Iterator[Span]:
    """Context manager creating a linked child OpenTelemetry span with error status capture."""
    tracer = get_tracer(tracer_name)
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for key, value in attributes.items():
                if value is not None:
                    span.set_attribute(key, value)
        try:
            yield span
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            raise
