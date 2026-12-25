"""Confirming an email address. A new account cannot sign in until its owner has opened the link sent to the
address, so nobody can use an address that is not theirs.

The code is random, only its hash is stored, it works once and for 24 hours. The link has the code after
`#`, and the page sends it with POST: a program that opens links by itself (a mail scanner, a preview)
neither changes anything nor burns the code.

The code alone is not enough: the page also asks for the password typed when registering. Anyone can register
an address, and the link then goes to its real owner; without the password, that owner's click would switch on
an account whose password a stranger chose.
"""

import secrets
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app import mail
from app.auth import limits
from app.auth.models import User
from app.auth.security import check_password, code_hash
from app.db import get_db

router = APIRouter(prefix="/auth", tags=["auth"])

VALID_FOR = timedelta(hours=24)
RESEND_AFTER = timedelta(seconds=60)
# The same answer whether or not the address exists, is waiting, or was asked for a minute ago.
ASKED = {"detail": "If this address is waiting for confirmation, an email is on its way."}


def require_mail() -> None:
    if not mail.configured():
        raise HTTPException(503, "Email is not set up on this server")


def new_code() -> str:
    return secrets.token_urlsafe(32)


def confirmation_message(email: str, code: str) -> mail.Message:
    return mail.Message(
        to=email,
        subject="Confirm your email address for StockFlow",
        body=(
            "Open this link to confirm your email address:\n\n"
            f"{mail.web_address()}/confirm#code={code}\n\n"
            "The page asks for the password you chose when registering. "
            "The link works once and for 24 hours. If you did not ask for this, ignore this email.\n"
        ),
    )


def already_registered_message(email: str) -> mail.Message:
    return mail.Message(
        to=email,
        subject="You already have a StockFlow account",
        body=(
            "Someone, perhaps you, tried to register this address again. You have an account already:\n\n"
            f"Sign in: {mail.web_address()}/\n"
            f"Forgot your password: {mail.web_address()}/forgot\n\n"
            "Once signed in you can make another company from the menu with the company's name. "
            "If this was not you, ignore this email: nothing has changed.\n"
        ),
    )


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=100)
    password: str = Field(max_length=72, pattern=r"^[ -~]+$")  # as for signing in


class ResendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr


@router.post("/confirm", status_code=204)
def confirm(data: ConfirmIn, db: Session = Depends(get_db)):
    invalid = HTTPException(404, "This link is not valid or has expired")  # unknown, used and expired look the same
    usable = (
        User.confirm_code_hash == code_hash(data.code),
        User.confirm_expires_at > func.now(),
        User.confirmed_at.is_(None),
    )
    password_hash = db.scalar(select(User.password_hash).where(*usable))
    db.rollback()  # no connection held during the slow password check
    if password_hash is None:
        raise invalid
    if not check_password(data.password, password_hash):  # the code stays usable: it may be a typing mistake
        raise HTTPException(401, "Wrong password. Use the one chosen when this address was registered.")
    # Check and mark in one statement: of any number of requests with the same code, one matches. A new code or a new
    # registration meanwhile has another hash, so the password checked above is this account's.
    confirmed = db.execute(
        update(User)
        .where(*usable)
        .values(confirmed_at=func.now(), confirm_code_hash=None, confirm_expires_at=None)
        .returning(User.id)
    ).first()
    if confirmed is None:
        raise invalid
    db.commit()


@router.post("/resend-confirmation", status_code=202)
def resend(data: ResendIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    require_mail()
    limits.count_mail(db, "resend", request)
    email = data.email.lower()
    code = new_code()
    # One statement decides: the account exists, waits for confirmation, and was not mailed in the last
    # minute. The new code replaces the old one, so an older link stops working.
    due = db.execute(
        update(User)
        .where(
            User.email == email,
            User.confirmed_at.is_(None),
            or_(User.confirm_sent_at.is_(None), User.confirm_sent_at < func.now() - RESEND_AFTER),
        )
        .values(confirm_code_hash=code_hash(code), confirm_expires_at=func.now() + VALID_FOR, confirm_sent_at=func.now())
        .returning(User.id)
    ).first()
    db.commit()
    if due is not None:
        background.add_task(mail.send_safely, confirmation_message(email, code))
    return ASKED
