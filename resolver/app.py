"""
app.py — HTTP resolver service

Exposes a single endpoint that accepts GS1 Digital Link URI paths,
parses them, and responds according to content negotiation rules:

  Accept: text/html                  → 302 to the default link's href
  Accept: application/linkset+json   → 200 RFC 9264 link-set
  Accept: application/ld+json        → 200 JSON-LD link-set
  Accept: application/json           → 200 link-set (RFC 9264 shape)
  Accept: */*  (or anything else)    → 200 link-set (RFC 9264 shape)

Per GS1 DL §6.4 the `?linkType=` query parameter narrows the response to a
single relation when supplied.

The service also publishes its GS1 resolver description file at
`/.well-known/gs1resolver`, as required of a conformant resolver.

Run with:
    uvicorn resolver.app:app --host 0.0.0.0 --port 8080

Or via Docker:
    docker run -p 8080:8080 -v ./config/routes.yaml:/app/config/routes.yaml \
      ghcr.io/grigolatoe/gs1-digital-link-resolver:latest
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse

from . import __version__ as _package_version
from . import metrics, tracing
from .linkset import build_jsonld, build_linkset, default_link_href
from .logging_config import configure_logging
from .negotiate import select_media_type
from .parser import parse, validate_gtin14
from .router import Router
from .wellknown import WELL_KNOWN_PATH, build_well_known

CONFIG_PATH = Path(os.environ.get("CONFIG_PATH", "/app/config/routes.yaml"))

#: Re-exported from the package so the service, the packaging metadata and the
#: build-info metric can never disagree (they did once — see CHANGELOG 1.0.0).
VERSION = _package_version

configure_logging(os.environ.get("LOG_LEVEL", "INFO"))
_access_log = logging.getLogger("resolver.access")

# Request paths excluded from per-request access logging to keep logs signal-rich
# (liveness probes and metric scrapes are high-frequency, low-information).
_LOG_EXCLUDE = {"/healthz", "/metrics"}

app = FastAPI(
    title="GS1 Digital Link Resolver",
    description="Open-source resolver for EU Digital Product Passports",
    version=VERSION,
    license_info={"name": "Apache 2.0", "url": "https://www.apache.org/licenses/LICENSE-2.0"},
)
metrics.set_version(VERSION)
# Optional OpenTelemetry tracing: a silent no-op unless the [otel] extra is
# installed and OTEL_* environment variables configure an exporter.
tracing.init()


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Assign/propagate a request id, time the request, emit one structured
    access-log line, and echo the id back in the X-Request-ID header."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    start = time.monotonic()
    if tracing.enabled() and request.url.path not in _LOG_EXCLUDE:
        with tracing.server_span(request.method, request.headers) as span:
            span.set_attribute("url.path", request.url.path)
            span.set_attribute("resolver.request_id", request_id)
            response = await call_next(request)
            route = getattr(request.scope.get("route"), "path", None)
            tracing.finish_server_span(span, response.status_code, route)
    else:
        response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    if request.url.path not in _LOG_EXCLUDE:
        _access_log.info(
            "request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round((time.monotonic() - start) * 1000, 2),
            },
        )
    return response


_router: Router | None = None


def get_router() -> Router:
    global _router
    if _router is None:
        _router = Router(CONFIG_PATH)
    return _router


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.get("/metrics")
def prometheus_metrics() -> Response:
    return PlainTextResponse(metrics.render(), media_type=metrics.CONTENT_TYPE)


@app.get(WELL_KNOWN_PATH)
def gs1_resolver_description(request: Request) -> Response:
    """The GS1 resolver description file.

    Declared before the catch-all so the path is served as the discovery
    document rather than parsed as a GS1 Digital Link URI.

    ``resolverRoot`` falls back to the origin this request arrived on. Behind a
    TLS-terminating proxy that origin is only correct if the proxy's forwarded
    headers are honoured (run uvicorn with ``--proxy-headers``); operators who
    would rather not depend on that should set ``well_known.resolver_root``
    explicitly in routes.yaml.
    """
    router = get_router()
    document = build_well_known(
        router.well_known,
        routes=router.routes,
        request_root=str(request.base_url),
    )
    return JSONResponse(document, media_type="application/json")


@app.get("/{path:path}")
async def resolve(path: str, request: Request) -> Response:
    start = time.monotonic()
    full_path = "/" + path
    query_string = str(request.url.query)
    uri = full_path + (f"?{query_string}" if query_string else "")

    try:
        parsed = parse(uri)
    except ValueError as e:
        tracing.set_attributes({"resolver.outcome": "bad_request"})
        metrics.record_request("bad_request", time.monotonic() - start)
        return JSONResponse({"error": str(e)}, status_code=400)

    tracing.set_attributes(
        {
            "gs1.primary_ai": parsed.primary_ai,
            "gs1.link_type": parsed.link_type,
        }
    )
    if parsed.gtin and not validate_gtin14(parsed.gtin):
        tracing.set_attributes({"resolver.outcome": "bad_request"})
        metrics.record_request("bad_request", time.monotonic() - start)
        return JSONResponse(
            {"error": f"Invalid GTIN-14 check digit: {parsed.gtin}"},
            status_code=400,
        )

    result = get_router().resolve(parsed)
    if result is None:
        tracing.set_attributes({"resolver.outcome": "not_found"})
        metrics.record_request("not_found", time.monotonic() - start)
        return JSONResponse({"error": "No route found for this identifier"}, status_code=404)

    target, link_types = result
    requested_lt = parsed.link_type
    accept = request.headers.get("accept", "")
    chosen = select_media_type(accept)

    router = get_router()
    validation = router.validator.validate(parsed, target).as_dict()
    # Drop validation entirely when the validator is a no-op so we don't
    # clutter responses for operators who haven't opted in.
    validation_payload = validation if validation.get("profile") else None
    if validation_payload is not None:
        metrics.record_validation(bool(validation.get("ok")))

    anchor = str(request.url)
    linkset = build_linkset(
        anchor=anchor,
        links=link_types,
        requested_link_type=requested_lt,
        validation=validation_payload,
    )

    if chosen == "text/html":
        href = default_link_href(linkset) or target
        tracing.set_attributes({"resolver.outcome": "redirect"})
        metrics.record_request("redirect", time.monotonic() - start)
        return RedirectResponse(url=href, status_code=302)

    tracing.set_attributes({"resolver.outcome": "resolved", "resolver.media_type": chosen})
    metrics.record_request("resolved", time.monotonic() - start)
    if chosen == "application/ld+json":
        return JSONResponse(build_jsonld(linkset), media_type="application/ld+json")
    return JSONResponse(linkset, media_type=chosen)
