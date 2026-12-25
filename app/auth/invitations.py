"""Joining an existing company. An admin invites one email address with one role; the person
who has the code and that address makes their account, once, within three days.

Someone who has an account in another company joins with the password of that account (ADR 0024).
"""

import secrets
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import exists, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import mail
from app.auth import limits
from app.auth.models import Invitation, Membership, Organization, User
from app.auth.routes import CookieOut, TokenOut, forget_unconfirmed, hand_out
from app.auth.security import PersonName, code_hash, check_password, create_token, hash_password, require_role, session_kind
from app.db import get_db

router = APIRouter(prefix="/invitations", tags=["invitations"])

VALID_FOR = timedelta(days=3)


def still_open():
    """SQL conditions of an invitation that can be used now."""
    return Invitation.used_at.is_(None), Invitation.revoked_at.is_(None), Invitation.expires_at > func.now()


def active_elsewhere():
    """SQL condition: a confirmed account that is in some company. Anyone can make an unconfirmed one for an address that
    is not theirs, and someone removed from their only company starts again."""
    return User.confirmed_at.is_not(None) & exists().where(Membership.user_id == User.id)


def invitation_message(email: str, company: str, role: str, code: str) -> mail.Message:
    return mail.Message(
        to=email,
        subject="You are invited to join a company on StockFlow",
        body=(
            f'You are invited to join "{company}" on StockFlow as {role}.\n\n'
            "Open this link and choose a password. If you have an account already, enter the password of that account:\n\n"
            f"{mail.web_address()}/join#code={code}\n\n"
            "It works once, for the address this email came to, and for 3 days. "
            "If you did not expect it, ignore this email.\n"
        ),
    )


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: Literal["admin", "manager", "employee"]


class AcceptIn(BaseModel):
    # No role and no company here: both come from the invitation.
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=100)
    name: PersonName
    email: EmailStr
    password: str = Field(min_length=8, max_length=72, pattern=r"^[ -~]+$")


def view(invitation: Invitation) -> dict:
    return {
        "id": invitation.id,
        "email": invitation.email,
        "role": invitation.role,
        "created_at": invitation.created_at,
        "expires_at": invitation.expires_at,
    }


@router.post("", status_code=201)
def invite(
    data: InviteIn,
    background: BackgroundTasks,
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    email = data.email.lower()
    organization_id = membership.organization_id
    # Whether the address has an account elsewhere is not said here: it is none of this company's business.
    here = exists().where(Membership.user_id == User.id, Membership.organization_id == organization_id)
    if db.scalar(select(User.id).where(User.email == email, here)) is not None:
        raise HTTPException(409, "Already a member of your company")
    limits.count_invitation(db, organization_id)
    # A new invitation replaces the open ones for this address: an old link stops working.
    db.execute(
        update(Invitation)
        .where(Invitation.organization_id == organization_id, Invitation.email == email, *still_open())
        .values(revoked_at=func.now())
    )
    code = secrets.token_urlsafe(32)
    invitation = Invitation(
        organization_id=organization_id,
        email=email,
        role=data.role,
        code_hash=code_hash(code),
        created_by=membership.user_id,
        expires_at=func.now() + VALID_FOR,
    )
    db.add(invitation)
    db.commit()
    # The code goes by email when the server can send one, and is shown here once in any case, so an
    # admin can pass the link on by hand when no email arrives.
    emailed = mail.configured()
    if emailed:
        company = " ".join(db.get(Organization, organization_id).name.split())[:100]  # one line, whatever was typed
        background.add_task(mail.send_safely, invitation_message(email, company, data.role, code))
    return {**view(invitation), "code": code, "emailed": emailed}


@router.get("")
def list_invitations(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """The open ones: not used, not revoked, not expired."""
    rows = db.scalars(
        select(Invitation)
        .where(Invitation.organization_id == membership.organization_id, *still_open())
        .order_by(Invitation.id)
        .limit(limit)
        .offset(offset)
    )
    return [view(row) for row in rows]


@router.delete("/{invitation_id}", status_code=204)
def revoke(
    invitation_id: int,
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    mine = (Invitation.id == invitation_id, Invitation.organization_id == membership.organization_id)
    if db.scalar(select(Invitation.id).where(*mine)) is None:
        raise HTTPException(404, "Invitation not found")
    # Conditional, so that a revoke and an accept at the same moment cannot both succeed.
    revoked = db.execute(update(Invitation).where(*mine, *still_open()).values(revoked_at=func.now()))
    if revoked.rowcount == 0:
        raise HTTPException(409, "The invitation is no longer open")
    db.commit()


@router.post("/accept", response_model=TokenOut | CookieOut, status_code=201)
def accept(data: AcceptIn, request: Request, response: Response, db: Session = Depends(get_db)):
    kind = session_kind(request)  # before the invitation is used: a refused request must leave it open
    email = data.email.lower()
    invalid = HTTPException(404, "This invitation is not valid for this email address")
    mine = (Invitation.code_hash == code_hash(data.code), Invitation.email == email, *still_open())
    # First without locks, because checking or hashing a password is slow on purpose.
    if db.scalar(select(Invitation.id).where(*mine)) is None:
        raise invalid  # one answer for unknown, used, expired, revoked and another address
    known_hash = db.scalar(select(User.password_hash).where(User.email == email, active_elsewhere()))
    if known_hash is not None:
        # The account is in use, and the admin who made the invitation has its code too: only its password proves who
        # this is. Counted like a sign-in, else an invitation would be a way around those limits.
        limits.count_login(db, email, request)
        if not check_password(data.password, known_hash):
            raise HTTPException(401, "This address already has an account. Enter the password of that account.")
        limits.forget_logins(db, email, request)
        db.commit()
        password_hash = known_hash
    else:
        password_hash = hash_password(data.password)
    # Check and mark in one statement. A second accept waits for the row, then no longer matches.
    taken = db.execute(
        update(Invitation)
        .where(*mine)
        .values(used_at=func.now())
        .returning(Invitation.organization_id, Invitation.role)
    ).first()
    if taken is None:
        raise invalid
    existing = db.scalar(select(User).where(User.email == email).with_for_update())
    version = 0
    if existing is not None and existing.confirmed_at is None:
        forget_unconfirmed(db, existing)  # as registering again does: nobody has used it
        existing = None
    elif existing is not None:
        # Read again after the lock: the account may have joined a company, or changed its password, since.
        in_use = db.scalar(select(Membership.user_id).where(Membership.user_id == existing.id).limit(1)) is not None
        if in_use and existing.password_hash != known_hash:
            db.rollback()  # also gives the invitation back
            raise HTTPException(409, "This account has just changed. Try again.")
        # Removed from a company earlier. Their old tokens may not have expired: they must not work again.
        version = secrets.randbelow(2**30) + 1
    # The code came to this address, so the address is confirmed.
    user = existing or User(email=email, confirmed_at=func.now())
    if known_hash is None:  # an account in use keeps its name and password
        user.name, user.password_hash = data.name, password_hash
        user.reset_code_hash = user.reset_expires_at = None
    try:
        db.add(user)
        db.flush()
        db.add(Membership(organization_id=taken.organization_id, user_id=user.id, role=taken.role, token_version=version,
                          chosen_at=func.now()))
        db.commit()  # the invitation is used only if the account exists
    except IntegrityError:
        db.rollback()  # also gives the invitation back
        raise HTTPException(409, "Already a member of this company, or registered at this very moment")
    return hand_out(kind, response, create_token(user.id, taken.organization_id, version))
