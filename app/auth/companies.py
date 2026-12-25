"""One person in several companies (ADR 0024). A token is for one company; switching gives a new one."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import limits
from app.auth.models import Membership, Organization
from app.auth.routes import CookieOut, TokenOut, hand_out
from app.auth.security import create_token, current_membership, session_kind
from app.db import get_db

router = APIRouter(tags=["companies"])


class SwitchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: int


class CompanyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)


@router.post("/auth/switch", response_model=TokenOut | CookieOut)
def switch(
    data: SwitchIn,
    request: Request,
    response: Response,
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    kind = session_kind(request)
    chosen = db.scalar(
        select(Membership).where(
            Membership.organization_id == data.company_id, Membership.user_id == membership.user_id))
    if chosen is None:
        raise HTTPException(404, "Company not found")  # also for one that exists: it is not this person's
    chosen.chosen_at = func.now()  # the next sign-in enters it
    version = chosen.token_version
    db.commit()
    return hand_out(kind, response, create_token(membership.user_id, data.company_id, version))


@router.post("/companies", status_code=201)
def create_company(
    data: CompanyIn,
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    """Another company for someone who has an account already; they become its admin. Registering is for new people."""
    limits.count_company(db, membership.user_id)
    organization = Organization(name=data.name)
    db.add(organization)
    db.flush()
    db.add(Membership(organization_id=organization.id, user_id=membership.user_id, role="admin"))
    answer = {"id": organization.id, "name": organization.name, "role": "admin"}
    db.commit()
    return answer
