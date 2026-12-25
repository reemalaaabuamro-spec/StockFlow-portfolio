from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(100))  # what the greeting says; typed when registering or joining
    password_hash: Mapped[str] = mapped_column(String(100))
    # NULL until the owner opened the link sent to the address (app/auth/confirmation.py).
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirm_code_hash: Mapped[str | None] = mapped_column(String(64), unique=True)  # never the code itself
    confirm_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirm_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A forgotten password (app/auth/reset.py).
    reset_code_hash: Mapped[str | None] = mapped_column(String(64), unique=True)  # never the code itself
    reset_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reset_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'manager', 'employee')", name="ck_memberships_role"),
    )

    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20))
    # A token names the version it was made for; raising this ends every token given out so far (ADR 0022).
    token_version: Mapped[int] = mapped_column(default=0, server_default="0")
    chosen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # sign-in enters the latest


class EndedToken(Base):
    """A token someone logged out of. The row is needed only until the token expires."""

    __tablename__ = "ended_tokens"

    jti: Mapped[str] = mapped_column(String(32), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AttemptCount(Base):
    """How often something was tried in the current window (app/auth/limits.py)."""

    __tablename__ = "attempt_counts"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)  # a hash of what is limited
    count: Mapped[int]
    resets_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Invitation(Base):
    """An admin's permission for one email address to join one company with one role, once."""

    __tablename__ = "invitations"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'manager', 'employee')", name="ck_invitations_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[str] = mapped_column(String(20))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)  # the code itself is never stored
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
