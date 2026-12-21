"""Protection that applies to every request, before any endpoint runs."""

import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

from app.imports import routes as imports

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
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Expected-User"],
        expose_headers=["Retry-After", "Idempotent-Replayed"],
    )


def protect(app: FastAPI):
    app.add_middleware(BodyLimit)
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(DataError, bad_value)
    # Added last = runs first, so that refusals such as 413 are readable by the page too.
    allow_frontend(app, os.environ.get("FRONTEND_ORIGIN", ""))
