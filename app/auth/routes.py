from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.models import Membership, Organization, User
from app.auth.security import check_password, create_token, current_membership, hash_password
from app.db import get_db

router = APIRouter(prefix="/auth", tags=["auth"])
me_router = APIRouter(tags=["auth"])


class RegisterIn(BaseModel):
    # "forbid": a client that sends organization_id or role is told so, not silently obeyed.
    model_config = ConfigDict(extra="forbid")

    organization_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    # bcrypt accepts at most 72 bytes.
    password: str = Field(min_length=8, max_length=72, pattern=r"^[ -~]+$")


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=72, pattern=r"^[ -~]+$")


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


@router.post("/register", response_model=TokenOut, status_code=201)
def register(data: RegisterIn, db: Session = Depends(get_db)):
    organization = Organization(name=data.organization_name)
    user = User(email=data.email.lower(), password_hash=hash_password(data.password))
    try:
        db.add_all([organization, user])
        db.flush()  # assigns the IDs, still inside the same transaction
        db.add(Membership(organization_id=organization.id, user_id=user.id, role="admin"))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Email already registered")
    return TokenOut(access_token=create_token(user.id, organization.id))


@router.post("/login", response_model=TokenOut)
def login(data: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if user is None or not check_password(data.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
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
    return {
        "email": db.get(User, membership.user_id).email,
        "role": membership.role,
        "organization": {"id": organization.id, "name": organization.name},
    }
