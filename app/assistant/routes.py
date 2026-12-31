from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.assistant import numbers, service
from app.auth import limits
from app.auth.models import Membership
from app.auth.security import current_membership
from app.db import get_db

router = APIRouter(prefix="/assistant", tags=["assistant"])


class Said(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class QuestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=500)
    history: Annotated[list[Said], Field(max_length=10)] = []  # what was said before, the oldest first
    code: str = Field("", max_length=100)


@router.get("/forecast")
def forecast(
    within_days: int | None = Query(None, ge=1, le=90),
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    """How long the stock of every product that sells will last. Works without a language model: these numbers are ours."""
    return {"items": numbers.running_out(db, membership.organization_id, within_days), "can_ask": service.configured(),
            "needs_code": not service.right_code("")}


@router.post("/questions")
def ask(data: QuestionIn, request: Request, membership: Membership = Depends(current_membership), db: Session = Depends(get_db)):
    if not service.configured():
        raise HTTPException(409, "Questions are not set up on this server. The forecast works without them.")
    if not service.right_code(""):
        limits.count_code(db, request)  # before the check, so guesses sent together are all counted
        if not service.right_code(data.code):
            raise HTTPException(403, "This access code is not right.")
    limits.count_question(db, request, membership.user_id, membership.organization_id)  # also ends the transaction
    db.close()  # the connection goes back to the pool before the slow part (docs/incidents/0001)
    try:
        return service.ask(membership.organization_id, data.question, [said.model_dump() for said in data.history])
    except service.Unavailable as reason:
        raise HTTPException(503, str(reason)) from reason
