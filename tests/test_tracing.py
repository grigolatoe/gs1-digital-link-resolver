"""
Optional OpenTelemetry tracing (issue #5).

The first half needs no OpenTelemetry package: it pins down when tracing turns
on and that the helpers are silent no-ops otherwise, including with the
``[otel]`` extra absent. The second half exercises the enabled path against an
in-memory exporter and is skipped when ``opentelemetry-sdk`` is not installed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from resolver import tracing
from resolver.parser import parse
from resolver.validator import HttpValidator

EXAMPLE_CONFIG = Path(__file__).parent.parent / "config" / "routes.example.yaml"
TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACEPARENT = f"00-{TRACE_ID}-00f067aa0ba902b7-01"


@pytest.fixture(autouse=True)
def _reset_tracing():
    """Every test leaves tracing disabled, as the rest of the suite expects."""
    yield
    tracing.init(env={})


# --- When tracing turns on ---------------------------------------------------


@pytest.mark.parametrize(
    "env, expected",
    [
        ({}, False),
        ({"OTEL_SERVICE_NAME": "resolver"}, False),
        ({"OTEL_TRACES_EXPORTER": "none"}, False),
        ({"OTEL_TRACES_EXPORTER": "console"}, True),
        ({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318"}, True),
        ({"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://collector:4318/v1/traces"}, True),
        ({"OTEL_TRACES_EXPORTER": "otlp", "OTEL_SDK_DISABLED": "true"}, False),
    ],
)
def test_enabled_only_when_otel_env_configures_an_exporter(env, expected) -> None:
    assert tracing._configured(env) is expected


def test_unconfigured_is_a_silent_noop() -> None:
    assert tracing.init(env={}) is False
    assert tracing.enabled() is False
    headers: dict[str, str] = {}
    with tracing.server_span("GET", {}) as span:
        span.set_attribute("k", "v")
        tracing.finish_server_span(span, 200, "/x")
        tracing.set_attributes({"k": "v"})
    with tracing.client_span("POST", "https://v.test", headers):
        pass
    assert headers == {}


def test_missing_extra_degrades_to_noop(monkeypatch) -> None:
    """OTEL_* set but the [otel] extra absent: disabled, one log line, no raise."""
    monkeypatch.setitem(sys.modules, "opentelemetry", None)
    logged: list[str] = []
    monkeypatch.setattr(tracing._log, "warning", lambda msg, *a: logged.append(msg))

    assert tracing.init(env={"OTEL_EXPORTER_OTLP_ENDPOINT": "http://c:4318"}) is False
    assert tracing.enabled() is False
    assert len(logged) == 1 and "[otel]" in logged[0]


def test_missing_extra_and_unconfigured_logs_nothing(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "opentelemetry", None)
    logged: list[str] = []
    monkeypatch.setattr(tracing._log, "warning", lambda msg, *a: logged.append(msg))
    assert tracing.init(env={}) is False
    assert logged == []


# --- Enabled path (needs the [otel] extra) -----------------------------------


@pytest.fixture
def exporter():
    pytest.importorskip("opentelemetry.sdk")
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    import resolver.app  # noqa: F401  (its import-time tracing.init() must run first)

    memory = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(memory))
    assert tracing.init(tracer_provider=provider) is True
    return memory


@pytest.fixture
def client() -> TestClient:
    os.environ["CONFIG_PATH"] = str(EXAMPLE_CONFIG)
    import resolver.app as app_module

    app_module.CONFIG_PATH = EXAMPLE_CONFIG
    app_module._router = None
    return TestClient(app_module.app)


def test_one_server_span_per_request(exporter, client) -> None:
    from opentelemetry.trace import SpanKind

    response = client.get(
        "/01/09780345418913/21/SER123?linkType=gs1:pip",
        headers={
            "Accept": "application/linkset+json",
            "X-Request-ID": "req-42",
            "traceparent": TRACEPARENT,
        },
    )
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "req-42"

    (span,) = exporter.get_finished_spans()
    assert span.kind is SpanKind.SERVER
    assert span.name == "GET /{path:path}"
    # Continues the caller's trace rather than starting a new one.
    assert format(span.context.trace_id, "032x") == TRACE_ID
    attrs = dict(span.attributes)
    assert attrs["resolver.request_id"] == "req-42"
    assert attrs["http.request.method"] == "GET"
    assert attrs["http.route"] == "/{path:path}"
    assert attrs["http.response.status_code"] == 200
    assert attrs["resolver.outcome"] == "resolved"
    assert attrs["gs1.primary_ai"] == "01"
    assert attrs["gs1.link_type"] == "gs1:pip"


def test_generated_request_id_is_the_span_attribute(exporter, client) -> None:
    response = client.get(
        "/01/09780345418913", headers={"Accept": "text/html"}, follow_redirects=False
    )
    assert response.status_code == 302
    (span,) = exporter.get_finished_spans()
    assert span.attributes["resolver.request_id"] == response.headers["X-Request-ID"]
    assert span.attributes["resolver.outcome"] == "redirect"


@pytest.mark.parametrize(
    "path, status, outcome",
    [("/01/09780345418914", 400, "bad_request"), ("/no/ais/here", 400, "bad_request")],
)
def test_client_errors_are_annotated_not_errored(exporter, client, path, status, outcome):
    from opentelemetry.trace import StatusCode

    assert client.get(path).status_code == status
    (span,) = exporter.get_finished_spans()
    assert span.attributes["resolver.outcome"] == outcome
    assert span.attributes["http.response.status_code"] == status
    assert span.status.status_code is not StatusCode.ERROR


def test_probes_and_scrapes_are_not_traced(exporter, client) -> None:
    client.get("/healthz")
    client.get("/metrics")
    assert exporter.get_finished_spans() == ()


def test_http_validator_call_is_a_child_client_span(exporter, monkeypatch) -> None:
    import httpx
    from opentelemetry.trace import SpanKind

    sent: dict[str, str] = {}

    def fake_post(url, json, timeout, headers):
        sent.update(headers)
        return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    validator = HttpValidator(endpoint="https://v.test/validate")
    with tracing.server_span("GET", {"traceparent": TRACEPARENT}):
        assert validator.validate(parse("/01/09780345418913"), "https://dpp.test/p").ok

    child, parent = exporter.get_finished_spans()
    assert child.kind is SpanKind.CLIENT
    assert child.parent.span_id == parent.context.span_id
    assert child.attributes["url.full"] == "https://v.test/validate"
    assert child.attributes["http.response.status_code"] == 200
    # Downstream validator receives the same trace.
    assert sent["traceparent"].split("-")[1] == TRACE_ID
