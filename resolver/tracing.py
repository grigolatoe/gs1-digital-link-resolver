"""
tracing.py: optional OpenTelemetry tracing.

Tracing is off unless two things are true:

  1. the optional ``[otel]`` extra is installed
     (``opentelemetry-api``, ``opentelemetry-sdk`` and the OTLP/HTTP exporter);
  2. the operator configured an exporter through the standard ``OTEL_*``
     environment variables (``OTEL_TRACES_EXPORTER`` or an
     ``OTEL_EXPORTER_OTLP_[TRACES_]ENDPOINT``), and ``OTEL_SDK_DISABLED`` is
     not ``true``.

Otherwise every helper here is a silent no-op, mirroring how the ``schema``
and ``http`` validators degrade when the ``[validators]`` extra is absent:
the core install gains no dependency and no behaviour change.

When enabled the resolver emits one SERVER span per request (W3C
``traceparent`` honoured on the way in) and, for the ``http`` validator, one
CLIENT child span around the outbound call with the trace context injected
into its headers. The existing ``X-Request-ID`` is recorded on the server
span as ``resolver.request_id``; there is no second correlation identifier.

If a tracer provider is already installed globally (for example by
``opentelemetry-instrument``), it is reused rather than replaced.
"""

from __future__ import annotations

import contextlib
import logging
import os
from collections.abc import Iterator, Mapping, MutableMapping
from typing import Any

_log = logging.getLogger("resolver.tracing")

#: Instrumentation scope name reported on every span.
SCOPE = "resolver"

# The active tracer, or None when tracing is disabled (the default).
_tracer: Any = None


class _NoOpSpan:
    """Stand-in yielded when tracing is off, so call sites need no branching."""

    def set_attribute(self, key: str, value: Any) -> None:
        pass


_NOOP_SPAN = _NoOpSpan()


def _configured(env: Mapping[str, str]) -> bool:
    """True when the standard OTEL_* variables ask for trace export."""
    if env.get("OTEL_SDK_DISABLED", "").strip().lower() == "true":
        return False
    exporter = env.get("OTEL_TRACES_EXPORTER", "").strip().lower()
    if exporter:
        return exporter != "none"
    return bool(
        env.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or env.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    )


def init(env: Mapping[str, str] | None = None, tracer_provider: Any = None) -> bool:
    """Enable tracing if the extra is installed and OTEL_* asks for it.

    ``tracer_provider`` bypasses the environment check and uses the given
    provider directly (tests, or embedding applications that build their own).
    Returns whether tracing is now enabled. Safe to call more than once.
    """
    global _tracer
    _tracer = None
    env = os.environ if env is None else env
    if tracer_provider is None and not _configured(env):
        return False
    try:
        from opentelemetry import trace
    except ImportError:
        _log.warning(
            "OTEL_* tracing variables are set but the [otel] extra is not installed; "
            "tracing disabled."
        )
        return False

    from . import __version__

    if tracer_provider is None:
        tracer_provider = trace.get_tracer_provider()
        if isinstance(tracer_provider, trace.ProxyTracerProvider):
            try:
                tracer_provider = _build_provider(env)
            except ImportError:
                _log.warning(
                    "opentelemetry-sdk or its exporter is not installed; tracing disabled."
                )
                return False
            trace.set_tracer_provider(tracer_provider)
    _tracer = tracer_provider.get_tracer(SCOPE, __version__)
    return True


def _build_provider(env: Mapping[str, str]) -> Any:
    """Build an SDK tracer provider from OTEL_* (service name, sampler, exporter)."""
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

    # Resource.create() reads OTEL_SERVICE_NAME and OTEL_RESOURCE_ATTRIBUTES;
    # only fill in a service name when the operator set neither.
    resource = Resource.create()
    if str(resource.attributes.get("service.name", "")).startswith("unknown_service"):
        resource = resource.merge(Resource({"service.name": "gs1-digital-link-resolver"}))
    provider = TracerProvider(resource=resource)
    exporters = [e.strip().lower() for e in (env.get("OTEL_TRACES_EXPORTER") or "otlp").split(",")]
    for name in exporters:
        if name == "console":
            exporter: Any = ConsoleSpanExporter()
        elif name == "otlp":
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            exporter = OTLPSpanExporter()
        else:
            _log.warning("Unsupported OTEL_TRACES_EXPORTER value %r ignored.", name)
            continue
        provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider


def enabled() -> bool:
    return _tracer is not None


@contextlib.contextmanager
def server_span(method: str, headers: Mapping[str, str]) -> Iterator[Any]:
    """One SERVER span per request, parented on an incoming ``traceparent``."""
    if _tracer is None:
        yield _NOOP_SPAN
        return
    from opentelemetry import propagate, trace

    with _tracer.start_as_current_span(
        method,
        context=propagate.extract(headers),
        kind=trace.SpanKind.SERVER,
        attributes={"http.request.method": method},
    ) as span:
        yield span


def finish_server_span(span: Any, status_code: int, route: str | None) -> None:
    """Set the response attributes and the span name ``{method} {route}``."""
    if _tracer is None:
        return
    span.set_attribute("http.response.status_code", status_code)
    if route:
        span.set_attribute("http.route", route)
        span.update_name(f"{span.name} {route}")
    if status_code >= 500:
        from opentelemetry.trace import Status, StatusCode

        span.set_status(Status(StatusCode.ERROR))


def set_attributes(attributes: Mapping[str, Any]) -> None:
    """Annotate the current span; ``None`` values are skipped. No-op when off."""
    if _tracer is None:
        return
    from opentelemetry import trace

    span = trace.get_current_span()
    for key, value in attributes.items():
        if value is not None:
            span.set_attribute(key, value)


@contextlib.contextmanager
def client_span(method: str, url: str, headers: MutableMapping[str, str]) -> Iterator[Any]:
    """A CLIENT child span around an outbound call; injects ``traceparent``."""
    if _tracer is None:
        yield _NOOP_SPAN
        return
    from opentelemetry import propagate, trace

    with _tracer.start_as_current_span(
        method,
        kind=trace.SpanKind.CLIENT,
        attributes={"http.request.method": method, "url.full": url},
    ) as span:
        propagate.inject(headers)
        yield span
