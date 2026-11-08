"""OpenTelemetry tracing for the API.

WHY THIS EXISTS
    The frontend rewrites /api to this service, so one page load crosses Next.js -> FastAPI ->
    Postgres -> DeepSeek. Metrics tell you the pod is busy. Logs tell you what one process thought.
    Neither tells you WHICH HOP took the 800 ms, and that is the question anyone actually asks.

DESIGN DECISIONS
    Disabled unless OTEL_EXPORTER_OTLP_ENDPOINT is set. Local test runs and CI stay silent, offline
    and fast; the same image traces in the cluster without a second build.

    Every entry point swallows its own failure. An exporter that cannot reach its collector must never
    stop the API from serving requests -- observability that can take down the thing it observes is a
    liability, not a feature.

    Health and readiness are excluded. The kubelet probes every few seconds; without the exclusion
    they would be most of the trace volume and none of the information.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

EXCLUDED_URLS = "/api/health,/api/ready,/health,/ready"


def setup_tracing(app, engine=None) -> bool:
    """Attach OTLP tracing to the app. Returns True when tracing is active."""
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        log.info("tracing disabled: OTEL_EXPORTER_OTLP_ENDPOINT is not set")
        return False

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        service = os.environ.get("OTEL_SERVICE_NAME", "job-assistant-api")
        environment = os.environ.get("ENVIRONMENT", "development")

        provider = TracerProvider(
            resource=Resource.create(
                {
                    "service.name": service,
                    "deployment.environment": environment,
                    # Makes a trace answer "which release was this?" without a second lookup.
                    "service.version": os.environ.get("IMAGE_TAG", "unknown"),
                }
            )
        )
        # insecure=True: the collector is on the cluster network, not behind TLS. gRPC without
        # credentials; a TLS handshake to Tempo's plain 4317 would hang, not fail.
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True)))
        trace.set_tracer_provider(provider)

        FastAPIInstrumentor.instrument_app(app, excluded_urls=EXCLUDED_URLS)

        if engine is not None:
            try:
                from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

                SQLAlchemyInstrumentor().instrument(engine=engine)
            except Exception:  # noqa: BLE001
                log.warning("sqlalchemy tracing unavailable", exc_info=True)

        # Outbound HTTP: the DeepSeek and document-fetch calls become spans instead of gaps.
        try:
            from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

            HTTPXClientInstrumentor().instrument()
        except Exception:  # noqa: BLE001
            log.warning("httpx tracing unavailable", exc_info=True)

        log.info("tracing enabled: service=%s endpoint=%s", service, endpoint)
        return True
    except Exception:  # noqa: BLE001
        log.warning("tracing could not be enabled; serving without it", exc_info=True)
        return False
