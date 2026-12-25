import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import StringConstraints
from sqlalchemy import delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth.models import EndedToken, Membership
from app.db import get_db

SECRET_KEY = os.environ["SECRET_KEY"]
if len(SECRET_KEY) < 32:
    raise RuntimeError("SECRET_KEY must be at least 32 characters")

bearer = HTTPBearer(auto_error=False)


# A person's name: one line, no control characters (the database refuses NUL, and a newline would break an email).
PersonName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$")
]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def check_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


# Compared when the email is unknown, so that answer takes as long as a wrong password and does not tell the two apart.
NO_ACCOUNT_HASH = hash_password(secrets.token_urlsafe(32))


TOKEN_LIFETIME = timedelta(hours=1)
# The browser's session: a cookie the page's JavaScript cannot read (ADR 0019). API clients send a Bearer token.
SESSION_COOKIE = "stockflow_session"
# Methods that change something. With a cookie, they must come from our page (the Origin check below).
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def create_token(user_id: int, organization_id: int, version: int = 0) -> str:
    payload = {
        "sub": str(user_id),
        "org": organization_id,
        "ver": version,  # Membership.token_version
        "jti": secrets.token_hex(16),  # names this one token, so that logging out can end it
        "exp": datetime.now(timezone.utc) + TOKEN_LIFETIME,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")


def frontend_origin() -> str:
    """The one page allowed to use the cookie. Empty: no page is, so no cookie is ever set."""
    return os.environ.get("FRONTEND_ORIGIN", "").rstrip("/")


def from_our_page(request: Request) -> bool:
    """Is the Origin header our page's? Browsers always send it with a POST; a page elsewhere cannot set it."""
    origin = frontend_origin()
    return bool(origin) and request.headers.get("origin") == origin


def _authenticate(request: Request, credentials: HTTPAuthorizationCredentials | None, db: Session,
                  expect_user: bool) -> Membership:
    unauthorized = HTTPException(401, "Invalid or missing token")
    cookie = request.cookies.get(SESSION_COOKIE)
    if credentials is not None and cookie is not None:
        # Two answers to "who is calling": refuse rather than pick one by a rule nobody sees.
        raise HTTPException(400, "Send either the session cookie or a Bearer token, not both")
    if credentials is not None:
        token = credentials.credentials
    elif cookie is not None:
        # The browser sends a cookie with every request to us, also one a page elsewhere makes it send (CSRF).
        # SameSite=Strict stops other sites, not other ports or subdomains of the same site: hence this check.
        if request.method in UNSAFE_METHODS and not from_our_page(request):
            raise HTTPException(403, "This request did not come from the StockFlow page")
        token = cookie
    else:
        raise unauthorized
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"], options={"require": ["sub", "org", "exp"]})
    except jwt.InvalidTokenError:
        raise unauthorized
    # Read the role from the database, so a removed member loses access at once.
    found = db.execute(
        select(Membership, exists().where(EndedToken.jti == payload.get("jti")))
        .where(Membership.organization_id == payload["org"], Membership.user_id == int(payload["sub"]))
    ).first()
    membership, ended = found or (None, False)
    # A token from before versions existed has none; it counts as 0, the version every membership started with.
    if membership is None or ended or payload.get("ver", 0) != membership.token_version:
        raise unauthorized
    if cookie is not None and expect_user:
        # One cookie serves every tab. A tab still showing an account another tab has since replaced must not act
        # as the new one: an order or an invitation would land in the wrong company (ADR 0019).
        expected = request.headers.get("x-expected-user")
        if expected is None:
            raise HTTPException(400, "X-Expected-User is required with the session cookie")
        if expected != str(membership.user_id):
            raise HTTPException(409, "This browser is now signed in as another account")
        # The same person, but another tab switched to another of their companies (ADR 0024).
        company = request.headers.get("x-expected-company")
        if company is not None and company != str(membership.organization_id):
            raise HTTPException(409, "This browser is now signed in as another account")
    # Give the connection back now. Otherwise this request keeps a pooled connection while it
    # waits for a worker thread to run the endpoint, and under load every connection is held
    # by a request waiting for a thread while every thread waits for a connection (deadlock).
    # Expunge first: rollback would otherwise expire the object and re-query it later.
    db.expunge(membership)
    db.rollback()
    return membership


def current_membership(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> Membership:
    """Authentication: who is calling, and for which organization."""
    return _authenticate(request, credentials, db, expect_user=True)


def session_owner(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> Membership:
    """The same, without X-Expected-User: for GET /me, which a page asks to learn whose the cookie is."""
    return _authenticate(request, credentials, db, expect_user=False)


def session_kind(request: Request) -> Literal["cookie", "bearer"]:
    """How a sign-in answers. Our page gets a cookie and never sees the token; a program (no Origin header: no
    browser) gets the token in the body, as before. Called before any work, so a refused request changes nothing.
    A page elsewhere is refused: it could otherwise sign our user in to an account of its own (login CSRF).
    The API's own pages (/docs) are same-origin: they get the token too, to paste into "Authorize"."""
    origin = request.headers.get("origin")
    if from_our_page(request):  # first: the page and the API may share one address (scripts/demo_server.py)
        return "cookie"
    if origin is None or origin == f"{request.url.scheme}://{request.headers.get('host')}":
        return "bearer"
    raise HTTPException(403, "This request did not come from the StockFlow page")


def end_token(db: Session, token: str) -> None:
    """Ends this one token before its hour is over. One that is not valid (any more) needs nothing."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"], options={"require": ["sub", "org", "exp"]})
    except jwt.InvalidTokenError:
        return
    if "jti" in payload:
        expires = datetime.fromtimestamp(payload["exp"], timezone.utc)
        db.execute(delete(EndedToken).where(EndedToken.expires_at < func.now()))
        db.execute(insert(EndedToken).values(jti=payload["jti"], expires_at=expires).on_conflict_do_nothing())
        db.commit()


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE, token,
        max_age=int(TOKEN_LIFETIME.total_seconds()),  # the cookie ends when its token does
        httponly=True,  # no JavaScript can read it, so a script injected into the page cannot carry it away
        samesite="strict",  # never sent with a request that another site starts
        secure=frontend_origin().startswith("https://"),  # over HTTPS only, whenever the page is on HTTPS
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, httponly=True, samesite="strict",
                           secure=frontend_origin().startswith("https://"), path="/")


def require_role(*roles: str):
    """Authorization: is this member allowed to do this."""

    def dependency(membership: Membership = Depends(current_membership)) -> Membership:
        if membership.role not in roles:
            raise HTTPException(403, "Not allowed for your role")
        return membership

    return dependency


def code_hash(code: str) -> str:
    """What is stored of an invitation or confirmation code. A plain hash is enough: the code is 256
    random bits, so it cannot be guessed from its hash."""
    return hashlib.sha256(code.encode()).hexdigest()
