"""Explicit metadata-only hybrid spans; no global SDK or HTTP instrumentation."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Span, Status, StatusCode


class HybridTelemetry:
    def __init__(self, connection_string: str | None) -> None:
        if not connection_string:
            raise ValueError("Agent hybrid requires APPLICATIONINSIGHTS_CONNECTION_STRING.")
        self.provider = TracerProvider(
            resource=Resource({"service.name": "asset-recon-hybrid", "service.version": "2"}),
            shutdown_on_exit=False,
        )
        self.exporter = AzureMonitorTraceExporter(
            connection_string=connection_string,
            disable_offline_storage=True,
            tracer_provider=self.provider,
        )
        self.memory = InMemorySpanExporter()
        self.provider.add_span_processor(SimpleSpanProcessor(self.memory))
        self.tracer = self.provider.get_tracer("lbrecon.hybrid")

    @contextmanager
    def span(self, name: str, attributes: dict[str, str | int | float]) -> Iterator[Span]:
        # No automatic exception recording: SDK exception text can contain customer evidence.
        try:
            with self.tracer.start_as_current_span(
                name, attributes=attributes, record_exception=False, set_status_on_exception=False
            ) as span:
                try:
                    yield span
                except Exception as exc:
                    span.set_status(Status(StatusCode.ERROR))
                    span.set_attribute("error.type", type(exc).__name__)
                    raise
        finally:
            spans = self.memory.get_finished_spans()
            self.memory.clear()
            if self.exporter.export(spans) != SpanExportResult.SUCCESS:
                raise RuntimeError(
                    "Hybrid trace export failed; checkpoint retained, run not verified."
                )

    def close(self) -> None:
        self.exporter.shutdown()
        self.provider.shutdown()
