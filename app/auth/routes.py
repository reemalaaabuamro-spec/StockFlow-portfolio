from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import mail
from app.auth.confirmation import (
    RESEND_AFTER, VALID_FOR, confirmation_message, new_code, require_mail,
)
from app.auth.models import Membership, Organization, User
from app.auth.security import (
    PersonName, check_password, code_hash, create_token, current_membership, hash_password,
)
from app.db import get_db

router = APIRouter(prefix="/auth", tags=["auth"])
CHECK_EMAIL = {"detail": "Check your email to confirm the address."}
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
    access_token: str
    token_type: str = "bearer"


@router.post("/register", status_code=202)
def register(data: RegisterIn, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Creates the company and its admin, who cannot sign in until the address is confirmed."""
    require_mail()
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
            raise HTTPException(409, "Email already registered")
        if existing.recent:
            return CHECK_EMAIL  # mailed a moment ago: nothing changes, nothing is sent
        # Waiting for confirmation, so nobody has used it: the new request replaces it. Otherwise anyone
        # could keep an address for themselves by registering it without owning it.
        forget_unconfirmed(db, existing.User)
    organization = Organization(name=data.organization_name)
    user = User(
        email=email, name=data.name, password_hash=password_hash, confirm_code_hash=code_hash(code),
        confirm_expires_at=func.now() + VALID_FOR, confirm_sent_at=func.now(),
    )
    try:
        db.add_all([organization, user])
        db.flush()  # assigns the IDs, still inside the same transaction
        db.add(Membership(organization_id=organization.id, user_id=user.id, role="admin"))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Email already registered")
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


@router.post("/login", response_model=TokenOut)
def login(data: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if user is None or not check_password(data.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    if user.confirmed_at is None:
        # Said only to someone who knows the password, so it tells a stranger nothing about the address.
        raise HTTPException(403, "Email not confirmed")
    membership = db.scalar(
        select(Membership)
        .where(Membership.user_id == user.id)
        .order_by(Membership.organization_id)
        .limit(1)
    )
    if membership is None:
        raise HTTPException(401, "Wrong email or password")
    return TokenOut(access_token=create_token(user.id, membership.organization_id))


@me_router.get("/me")
def me(membership: Membership = Depends(current_membership), db: Session = Depends(get_db)):
    """Who the token belongs to. The frontend uses the role only to decide what to show:
    every endpoint checks it again."""
    organization = db.get(Organization, membership.organization_id)
    user = db.get(User, membership.user_id)
    return {
        "email": user.email,
        "name": user.name,
        "role": membership.role,
        "organization": {"id": organization.id, "name": organization.name},
    }
