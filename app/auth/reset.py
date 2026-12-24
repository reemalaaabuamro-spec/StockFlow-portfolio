"""A forgotten password (ADR 0022). A link goes to the address; whoever opens it chooses a new password, once, within
an hour. It ends every session of the account: the old password may be why it is being changed.
"""

import secrets
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.orm import Session

from app import mail
from app.auth import limits
from app.auth.confirmation import RESEND_AFTER, require_mail
from app.auth.models import Membership, User
from app.auth.security import code_hash, hash_password
from app.db import get_db

router = APIRouter(prefix="/auth", tags=["auth"])

VALID_FOR = timedelta(hours=1)
# The same answer whether or not the address has an account, or was asked for a minute ago.
ASKED = {"detail": "If this address has an account, an email with a link is on its way."}


def reset_message(email: str, code: str) -> mail.Message:
    return mail.Message(
        to=email,
        subject="Choose a new password for StockFlow",
        body=(
            "Open this link to choose a new password:\n\n"
            f"{mail.web_address()}/reset#code={code}\n\n"
            "It works once and for one hour. If you did not ask for this, ignore this email: your password stays as it is.\n"
        ),
    )


class ForgotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr


class ResetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=72, pattern=r"^[ -~]+$")


@router.post("/forgot-password", status_code=202)
def forgot_password(data: ForgotIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    require_mail()
    limits.count_mail(db, "forgot", request)
    email = data.email.lower()
    code = secrets.token_urlsafe(32)
    # One statement decides, as for the confirmation email. An unconfirmed account gets nothing: it has its own link,
    # and a stranger may have made it. A new code replaces the old one.
    due = db.execute(
        update(User)
        .where(
            User.email == email,
            User.confirmed_at.is_not(None),
            exists().where(Membership.user_id == User.id),
            or_(User.reset_sent_at.is_(None), User.reset_sent_at < func.now() - RESEND_AFTER),
        )
        .values(reset_code_hash=code_hash(code), reset_expires_at=func.now() + VALID_FOR, reset_sent_at=func.now())
        .returning(User.id)
        .execution_options(synchronize_session=False)
    ).first()
    db.commit()
    if due is not None:
        background.add_task(mail.send_safely, reset_message(email, code))
    return ASKED


@router.post("/reset-password", status_code=204)
def reset_password(data: ResetIn, request: Request, db: Session = Depends(get_db)):
    invalid = HTTPException(404, "This link is not valid or has expired")  # unknown, used and expired look the same
    usable = (User.reset_code_hash == code_hash(data.code), User.reset_expires_at > func.now())
    known = db.scalar(select(User.id).where(*usable))
    db.rollback()  # no connection held while hashing, which is slow on purpose
    if known is None:
        raise invalid
    password_hash = hash_password(data.password)
    # Check and use up in one statement: of any number of requests with the same code, one matches.
    user = db.execute(
        update(User)
        .where(*usable)
        .values(password_hash=password_hash, reset_code_hash=None, reset_expires_at=None)
        .returning(User.id, User.email)
        .execution_options(synchronize_session=False)
    ).first()
    if user is None:
        raise invalid
    # Every token given out so far names the old version.
    db.execute(update(Membership).where(Membership.user_id == user.id).values(token_version=Membership.token_version + 1))
    limits.forget_logins(db, user.email, request)  # someone who forgot it has probably tried too often
    db.commit()
