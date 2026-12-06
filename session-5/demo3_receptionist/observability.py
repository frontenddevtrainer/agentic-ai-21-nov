"""Langfuse tracing for the front-desk team (OpenTelemetry + OpenInference's Agno instrumentation).

Every team run becomes one trace: the lead's reasoning, each delegation, each specialist's LLM calls and MCP tool calls,
with tokens and latency. It is switched on by LANGFUSE_PUBLIC_KEY + LANGFUSE_SECRET_KEY (+ LANGFUSE_HOST) and is a silent
no-op without them, so tests and plain local runs work unchanged.
"""
import base64
import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar

log = logging.getLogger(__name__)
_enabled = False
_role: ContextVar[str | None] = ContextVar("trace_role", default=None)


class _LangfuseTraceAttrs:
    """Stamps Langfuse's own trace attributes (OpenInference's tags are not mapped by Langfuse) on every span of a run."""

    def on_start(self, span, parent_context=None):
        role = _role.get()
        if role:
            span.set_attribute("langfuse.trace.tags", [f"role:{role}"])
            span.set_attribute("langfuse.trace.metadata.role", role)

    def on_end(self, span): ...
    def shutdown(self): ...
    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


def setup() -> bool:
    """Idempotent. Returns True when traces are being exported to Langfuse."""
    global _enabled
    if _enabled:
        return True
    pk, sk = os.environ.get("LANGFUSE_PUBLIC_KEY"), os.environ.get("LANGFUSE_SECRET_KEY")
    if not (pk and sk):
        return False
    try:
        from openinference.instrumentation.agno import AgnoInstrumentor
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        host = os.environ.get("LANGFUSE_HOST", "http://localhost:3100").rstrip("/")
        auth = base64.b64encode(f"{pk}:{sk}".encode()).decode()
        exporter = OTLPSpanExporter(endpoint=f"{host}/api/public/otel/v1/traces",
                                    headers={"Authorization": f"Basic {auth}", "x-langfuse-ingestion-version": "4"})
        provider = TracerProvider(resource=Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME", "front-desk")}))
        provider.add_span_processor(_LangfuseTraceAttrs())
        provider.add_span_processor(BatchSpanProcessor(exporter))
        AgnoInstrumentor().instrument(tracer_provider=provider)
        _enabled = True
        log.info("Langfuse tracing on -> %s", host)
    except Exception:  # monitoring must never take the front desk down
        log.exception("Could not start Langfuse tracing; continuing without it")
    return _enabled


def shutdown() -> None:
    """Flush buffered spans (call on process exit)."""
    if not _enabled:
        return
    from opentelemetry import trace

    provider = trace.get_tracer_provider()
    if hasattr(provider, "force_flush"):
        provider.force_flush()


@contextmanager
def attributes(user_id: str | None = None, session_id: str | None = None, role: str | None = None):
    """Tag every span started inside the block, so Langfuse can group by person, conversation and role."""
    if not _enabled:
        yield
        return
    from openinference.instrumentation import using_attributes

    token = _role.set(role)
    try:
        with using_attributes(user_id=user_id, session_id=session_id):
            yield
    finally:
        _role.reset(token)
