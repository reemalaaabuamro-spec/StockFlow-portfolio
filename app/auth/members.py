"""The people of a company: an admin lists them, changes a role, removes one (ADR 0023)."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.audit.models import AuditLog
from app.auth.models import Membership, User
from app.auth.security import require_role
from app.db import get_db

router = APIRouter(prefix="/members", tags=["members"])


class RoleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["admin", "manager", "employee"]


@router.get("")
def list_members(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(User.id, User.name, User.email, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.organization_id == membership.organization_id)
        .order_by(User.id)
        .limit(limit)
        .offset(offset)
    )
    return [dict(row._mapping) for row in rows]


def _lock(db: Session, caller: Membership, user_id: int) -> tuple[Membership, bool]:
    """The member to change, and whether they are the only admin. Locks them and every admin, always in the same
    order: two admins who remove each other at the same moment run one after the other, and a company never loses its
    last admin."""
    rows = db.scalars(
        select(Membership)
        .where(
            Membership.organization_id == caller.organization_id,
            or_(Membership.role == "admin", Membership.user_id == user_id),
        )
        .order_by(Membership.user_id)
        .with_for_update()
    ).all()
    admins = [row.user_id for row in rows if row.role == "admin"]
    if caller.user_id not in admins:  # lost the role while waiting for the lock
        raise HTTPException(403, "Not allowed for your role")
    member = next((row for row in rows if row.user_id == user_id), None)
    if member is None:
        raise HTTPException(404, "Member not found")
    return member, admins == [user_id]


def _audit(db: Session, caller: Membership, action: str, user_id: int, note: str):
    db.add(AuditLog(organization_id=caller.organization_id, user_id=caller.user_id, action=action, entity_id=user_id, note=note))


@router.put("/{user_id}")
def change_role(
    user_id: int,
    data: RoleIn,
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """Works at once, also for a signed-in member: the role is read from the database on every request."""
    member, only_admin = _lock(db, membership, user_id)
    if only_admin and data.role != "admin":
        raise HTTPException(409, "This is the only admin. Make someone else an admin first.")
    if member.role != data.role:
        _audit(db, membership, "member.role_changed", user_id, f"{member.role} to {data.role}")
        member.role = data.role
    user = db.get(User, user_id)
    answer = {"id": user.id, "name": user.name, "email": user.email, "role": data.role}
    db.commit()
    return answer


@router.delete("/{user_id}", status_code=204)
def remove_member(
    user_id: int,
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """Ends their access at once. The user row stays, because orders and the audit log name it; an invitation lets the
    same address join again."""
    member, only_admin = _lock(db, membership, user_id)
    if only_admin:
        raise HTTPException(409, "This is the only admin. Make someone else an admin first.")
    _audit(db, membership, "member.removed", user_id, f"was {member.role}")
    db.delete(member)
    db.commit()
