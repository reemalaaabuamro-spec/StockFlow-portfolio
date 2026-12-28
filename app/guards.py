"""Protection that applies to every request, before any endpoint runs."""

import os
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

from app.imports import routes as imports
from app.observe import RequestLog

MAX_BODY_BYTES = 1024 * 1024
MULTIPART_OVERHEAD = 64 * 1024  # headers and boundaries around an uploaded file
TOO_LARGE = "Request body is too large"


class BodyLimit:
    """Stops a large body while it arrives. Without this the whole upload is received and written
    to a temporary file before any code of ours, even the login check, gets to run."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = MAX_BODY_BYTES
        if scope["path"] == "/imports":
            limit = imports.MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            return await JSONResponse({"detail": TOO_LARGE}, status_code=413)(scope, receive, send)
        received = 0

        async def counted():  # a body without Content-Length is counted as it comes
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413, TOO_LARGE)
            return message

        await self.app(scope, counted, send)


class RequestLimit:
    """At most so many requests a minute from one address, so that one client cannot keep the API busy. Counted in the
    memory of each process, unlike the limits on signing in: a write to the database for every request would cost more
    than it protects. Not for the provider's webhooks, which are signed, nor for the host's health check."""

    FREE = ("/health", "/ready", "/metrics", "/webhooks/payments")

    def __init__(self, app):
        self.app = app
        self.minute, self.counts = 0, {}

    async def __call__(self, scope, receive, send):
        limit = int(os.environ.get("REQUESTS_PER_MINUTE", "600"))  # 0: none, for load tests
        if scope["type"] != "http" or limit <= 0 or scope["path"] in self.FREE:
            return await self.app(scope, receive, send)
        now = time.time()
        if int(now // 60) != self.minute:
            self.minute, self.counts = int(now // 60), {}
        client = scope["client"][0] if scope.get("client") else "unknown"
        self.counts[client] = self.counts.get(client, 0) + 1
        if self.counts[client] > limit:
            wait = str(60 - int(now % 60))
            answer = JSONResponse({"detail": "Too many requests. Try again in a minute."}, 429, {"Retry-After": wait})
            return await answer(scope, receive, send)
        await self.app(scope, receive, send)


def invalid_request(request: Request, error: RequestValidationError):
    """The default answer repeats what was sent, passwords included."""
    detail = [{key: item[key] for key in ("type", "loc", "msg")} for item in error.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


def bad_value(request: Request, error: DataError):
    """A value the database cannot hold: a NUL byte in a text, a number out of range."""
    return JSONResponse({"detail": "Invalid characters or a value out of range"}, status_code=422)


def allow_frontend(app: FastAPI, origin: str):
    """Lets a browser page from this one origin read our answers. Without an origin no page from
    elsewhere can. This is not access control: every request still needs its token or cookie."""
    if not origin:
        return
    if "*" in origin:
        raise RuntimeError("FRONTEND_ORIGIN must be one exact origin, not a wildcard")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin],
        # The page sends its session cookie, and may read the answer, only because this names one exact origin.
        # With credentials a wildcard would be worse than useless: the check above refuses it.
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Expected-User", "X-Expected-Company", "X-Request-ID"],
        expose_headers=["Retry-After", "Idempotent-Replayed", "X-Request-ID"],
    )


def protect(app: FastAPI):
    app.add_middleware(BodyLimit)
    app.add_middleware(RequestLimit)
    app.add_middleware(RequestLog)  # around the two above, so that their refusals are logged as well
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(DataError, bad_value)
    # Added last = runs first, so that refusals such as 413 are readable by the page too.
    allow_frontend(app, os.environ.get("FRONTEND_ORIGIN", ""))
