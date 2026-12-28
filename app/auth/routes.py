from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import mail
from app.auth import limits
from app.auth.confirmation import (
    RESEND_AFTER,
    VALID_FOR,
    already_registered_message,
    confirmation_message,
    new_code,
    require_mail,
)
from app.auth.models import Membership, Organization, User
from app.auth.security import (
    NO_ACCOUNT_HASH,
    SESSION_COOKIE,
    PersonName,
    bearer,
    check_password,
    clear_session_cookie,
    code_hash,
    create_token,
    current_membership,
    end_token,
    from_our_page,
    hash_password,
    session_kind,
    session_owner,
    set_session_cookie,
)
from app.db import get_db

router = APIRouter(prefix="/auth", tags=["auth"])
CHECK_EMAIL = {"detail": "Check your email to confirm the address.", "confirmed": False}
READY = {"detail": "Your company is ready. Sign in.", "confirmed": True}  # the public demo only
KEEP_UNCONFIRMED = timedelta(days=7)  # after the link has expired
me_router = APIRouter(tags=["auth"])


class RegisterIn(BaseModel):
    # "forbid": a client that sends organization_id or role is told so, not silently obeyed.
    model_config = ConfigDict(extra="forbid")

    organization_name: str = Field(min_length=1, max_length=200)
    name: PersonName
    email: EmailStr
    # bcrypt accepts at most 72 bytes.
    password: str = Field(min_length=8, max_length=72, pattern=r"^[ -~]+$")


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=72, pattern=r"^[ -~]+$")


class TokenOut(BaseModel):
    """For a program: the token, to send as "Authorization: Bearer ...". Our page gets CookieOut instead."""
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class CookieOut(BaseModel):
    """For our page: the session is in an HttpOnly cookie, and the body holds no token (ADR 0019)."""
    token_type: Literal["cookie"] = "cookie"


def hand_out(kind: str, response: Response, token: str) -> TokenOut | CookieOut:
    if kind == "cookie":
        set_session_cookie(response, token)
        return CookieOut()
    return TokenOut(access_token=token)


@router.post("/register", status_code=202)
def register(data: RegisterIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Creates the company and its admin, who cannot sign in until the address is confirmed."""
    skip = mail.confirmation_skipped()
    if not skip:
        require_mail()
    limits.count_mail(db, "register", request)
    forget_old_unconfirmed(db)
    email = data.email.lower()
    password_hash = hash_password(data.password)  # slow on purpose: before any row is locked
    code = new_code()
    existing = db.execute(
        select(User, (User.confirm_sent_at > func.now() - RESEND_AFTER).label("recent"))
        .where(User.email == email)
        .with_for_update()
    ).first()
    if existing is not None:
        if existing.User.confirmed_at is not None:
            if skip:  # the demo cannot send the email below
                raise HTTPException(409, "Email already registered")
            # The answer must not say that the address has an account. Its owner is told, at most once a minute.
            if not existing.recent:
                existing.User.confirm_sent_at = func.now()
                db.commit()
                background.add_task(mail.send_safely, already_registered_message(email))
            return CHECK_EMAIL
        if existing.recent:
            return CHECK_EMAIL  # mailed a moment ago: nothing changes, nothing is sent
        # Waiting for confirmation, so nobody has used it: the new request replaces it. Otherwise anyone
        # could keep an address for themselves by registering it without owning it.
        forget_unconfirmed(db, existing.User)
    organization = Organization(name=data.organization_name)
    user = User(
        email=email, name=data.name, password_hash=password_hash, confirm_code_hash=code_hash(code),
        confirm_expires_at=func.now() + VALID_FOR, confirm_sent_at=func.now(),
        confirmed_at=func.now() if skip else None,
    )
    try:
        db.add_all([organization, user])
        db.flush()  # assigns the IDs, still inside the same transaction
        db.add(Membership(organization_id=organization.id, user_id=user.id, role="admin"))
        db.commit()
    except IntegrityError:  # registered at this very moment by another request, which has sent the email
        db.rollback()
        if skip:
            raise HTTPException(409, "Email already registered")
        return CHECK_EMAIL
    if skip:
        return READY
    background.add_task(mail.send_safely, confirmation_message(email, code))
    return CHECK_EMAIL


def forget_unconfirmed(db: Session, user: User) -> None:
    """Its company and membership go with it: an account that never confirmed owns nothing else."""
    organizations = select(Membership.organization_id).where(Membership.user_id == user.id)
    mine = list(db.scalars(organizations))
    db.execute(delete(Membership).where(Membership.user_id == user.id))
    db.execute(delete(Organization).where(Organization.id.in_(mine)))
    db.execute(delete(User).where(User.id == user.id))
    db.flush()


def forget_old_unconfirmed(db: Session) -> None:
    """Accounts whose link ended a week ago, a few at a time: whoever registers pays for a little cleaning."""
    old = db.scalars(
        select(User)
        .where(User.confirmed_at.is_(None), User.confirm_expires_at < func.now() - KEEP_UNCONFIRMED)
        .limit(10)
        .with_for_update(skip_locked=True)
    ).all()
    for user in old:
        forget_unconfirmed(db, user)
    db.commit()


@router.post("/login", response_model=TokenOut | CookieOut)
def login(data: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    kind = session_kind(request)
    email = data.email.lower()
    limits.count_login(db, email, request)  # before the password check: guesses sent together are all counted
    user = db.scalar(select(User).where(User.email == email))
    # Always one password check, also for an unknown email: a faster answer would say it is unknown.
    right = check_password(data.password, user.password_hash if user else NO_ACCOUNT_HASH)
    if user is None or not right:
        raise HTTPException(401, "Wrong email or password")
    limits.forget_logins(db, email, request)
    db.commit()
    if user.confirmed_at is None:
        # Said only to someone who knows the password, so it tells a stranger nothing about the address.
        raise HTTPException(403, "Email not confirmed")
    membership = db.scalar(
        select(Membership)
        .where(Membership.user_id == user.id)
        .order_by(Membership.chosen_at.desc().nulls_last(), Membership.organization_id)  # where they were last
        .limit(1)
    )
    if membership is None:
        raise HTTPException(401, "Wrong email or password")
    return hand_out(kind, response, create_token(user.id, membership.organization_id, membership.token_version))


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
):
    """Removes the cookie and ends the token, so a copy of it stops working too (ADR 0025)."""
    if SESSION_COOKIE in request.cookies and not from_our_page(request):
        raise HTTPException(403, "This request did not come from the StockFlow page")
    clear_session_cookie(response)
    for token in {request.cookies.get(SESSION_COOKIE), credentials.credentials if credentials else None} - {None}:
        end_token(db, token)


@router.post("/logout-everywhere", status_code=204)
def logout_everywhere(
    response: Response, membership: Membership = Depends(current_membership), db: Session = Depends(get_db)
):
    """Ends every session of this person, on every device and in every company."""
    db.execute(
        update(Membership).where(Membership.user_id == membership.user_id).values(token_version=Membership.token_version + 1))
    db.commit()
    clear_session_cookie(response)


@me_router.get("/me")
def me(membership: Membership = Depends(session_owner), db: Session = Depends(get_db)):
    """Who the token or cookie belongs to. The page sends the id back as X-Expected-User. The frontend uses the role only to decide what to show:
    every endpoint checks it again."""
    organization = db.get(Organization, membership.organization_id)
    user = db.get(User, membership.user_id)
    companies = db.execute(
        select(Organization.id, Organization.name, Membership.role)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(Membership.user_id == user.id)
        .order_by(Organization.id)
    )
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": membership.role,
        "organization": {"id": organization.id, "name": organization.name},
        "companies": [dict(row._mapping) for row in companies],  # all of this person's, for the switch
    }
