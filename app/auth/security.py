import hashlib
import os
from datetime import datetime, timedelta, timezone
from typing import Annotated

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import StringConstraints
from sqlalchemy.orm import Session

from app.auth.models import Membership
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


def create_token(user_id: int, organization_id: int) -> str:
    payload = {
        "sub": str(user_id),
        "org": organization_id,
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")


def current_membership(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> Membership:
    """Authentication: who is calling, and for which organization."""
    unauthorized = HTTPException(401, "Invalid or missing token")
    if credentials is None:
        raise unauthorized
    try:
        payload = jwt.decode(
            credentials.credentials,
            SECRET_KEY,
            algorithms=["HS256"],
            options={"require": ["sub", "org", "exp"]},
        )
    except jwt.InvalidTokenError:
        raise unauthorized
    # Read the role from the database, so a removed member loses access at once.
    membership = db.get(Membership, (payload["org"], int(payload["sub"])))
    if membership is None:
        raise unauthorized
    # Give the connection back now. Otherwise this request keeps a pooled connection while it
    # waits for a worker thread to run the endpoint, and under load every connection is held
    # by a request waiting for a thread while every thread waits for a connection (deadlock).
    # Expunge first: rollback would otherwise expire the object and re-query it later.
    db.expunge(membership)
    db.rollback()
    return membership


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
