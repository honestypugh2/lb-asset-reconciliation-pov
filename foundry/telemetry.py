"""Explicit opt-in, metadata-only telemetry; importing this module exports nothing."""

from __future__ import annotations


def configure_telemetry(*, enabled: bool = False, connection_string: str | None = None) -> bool:
    """Do not instrument OpenAI/HTTP clients, prompts, rows, identifiers or exceptions."""
    if not enabled:
        return False
    if not connection_string:
        raise ValueError("Telemetry requires an explicit Application Insights connection string.")
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
    except ImportError as exc:
        raise RuntimeError(
            "Install the optional azure-monitor-opentelemetry dependency to enable telemetry."
        ) from exc
    configure_azure_monitor(
        connection_string=connection_string,
        instrumentation_options={
            name: {"enabled": False}
            for name in (
                "azure_sdk",
                "django",
                "fastapi",
                "flask",
                "httpx",
                "httpx2",
                "psycopg2",
                "requests",
                "urllib",
                "urllib3",
            )
        },
        disable_tracing=True,
        disable_metrics=True,
        disable_offline_storage=True,
        enable_live_metrics=False,
        enable_performance_counters=False,
        logger_name="lbrecon.ai.metadata",
    )
    return True
