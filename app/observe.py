"""Seeing what the running system does: one id per request, structured logs, and numbers for Prometheus (ADR 0026)."""

import json
import logging
import os
import re
import sys
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from fastapi.responses import JSONResponse
from prometheus_client import CollectorRegistry, Counter, Histogram

log = logging.getLogger("stockflow.api")

# The request being served, or, in a worker, the request that started the job. Every log line carries it.
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
GOOD_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")

registry = CollectorRegistry()
REQUESTS = Counter("stockflow_http_requests", "Requests answered", ["method", "route", "status"], registry=registry)
SECONDS = Histogram("stockflow_http_request_seconds", "Time to answer", ["method", "route"], registry=registry)


@contextmanager
def following(identifier: str | None):
    """Log lines written inside belong to this request."""
    token = request_id.set(identifier)
    try:
        yield
    finally:
        request_id.reset(token)


class JsonLines(logging.Formatter):
    """One JSON object per line, so that a log tool can filter on any field."""

    FIELDS = ("method", "route", "status", "ms")

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S") + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id.get(),
        }
        line |= {name: getattr(record, name) for name in self.FIELDS if hasattr(record, name)}
        if record.exc_info:
            line["error"] = record.exc_text or self.formatException(record.exc_info)  # exc_text: masked, see app.logsafe
        return json.dumps({k: v for k, v in line.items() if v is not None}, ensure_ascii=False)

    converter = time.gmtime


class Text(logging.Formatter):
    """For a person at a terminal."""

    def format(self, record: logging.LogRecord) -> str:
        record.request_id = request_id.get() or "-"
        return super().format(record)


class Stderr(logging.StreamHandler):
    """Looks sys.stderr up each time, because the tests replace it."""

    def __init__(self):
        logging.Handler.__init__(self)

    @property
    def stream(self):
        return sys.stderr


def setup_logging():
    """The same for the API and every worker. LOG_FORMAT=json for a server, plain text otherwise."""
    root = logging.getLogger()
    if not any(isinstance(handler, Stderr) for handler in root.handlers):
        handler = Stderr()
        as_json = os.environ.get("LOG_FORMAT") == "json"
        handler.setFormatter(JsonLines() if as_json else Text("%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s"))
        root.addHandler(handler)
    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs every call, also those that found nothing to do
    for name in ("uvicorn", "uvicorn.error"):  # the server's own messages in the same form
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True  # RequestLog writes a better line


class RequestLog:
    """Gives each request an id, answers it back, and writes one line and two numbers when it is done."""

    QUIET = ("/ready", "/health", "/metrics")  # asked every few seconds by machines

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        given = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        # A caller may bring its own id, to follow a request across systems. Anything else could forge log lines.
        identifier = given if GOOD_ID.fullmatch(given) else uuid.uuid4().hex
        started, status = time.perf_counter(), 0

        async def answer(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {**message, "headers": [*message["headers"], (b"x-request-id", identifier.encode())]}
            await send(message)

        with following(identifier):
            try:
                await self.app(scope, receive, answer)
            except Exception:
                log.exception("unexpected error")
                if status:  # the answer has begun: it cannot be replaced
                    raise
                failed = JSONResponse({"detail": f"Something went wrong on our side. Code: {identifier}"}, 500)
                await failed(scope, receive, answer)
            finally:
                self.note(scope, status or 500, time.perf_counter() - started)

    def note(self, scope, status: int, seconds: float):
        # The pattern (/orders/{order_id}), never the address: one time series per order would fill any memory.
        route = getattr(scope.get("route"), "path", "unknown")
        method = scope["method"] if route != "unknown" else "ANY"
        REQUESTS.labels(method, route, str(status)).inc()
        SECONDS.labels(method, route).observe(seconds)
        if scope["path"] not in self.QUIET:
            ms = round(seconds * 1000, 1)
            log.info("%s %s %s in %s ms", method, route, status, ms,
                     extra={"method": method, "route": route, "status": status, "ms": ms})
