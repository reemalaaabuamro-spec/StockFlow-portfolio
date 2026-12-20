"""Readiness: the database answers and its schema is the one this code expects."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.container import head_revision
from app.db import get_db

router = APIRouter(tags=["health"])
HEAD = head_revision()


@router.get("/ready")
def ready(db: Session = Depends(get_db)):
    try:
        current = db.scalar(text("SELECT version_num FROM alembic_version"))
    except SQLAlchemyError:
        current = None
    if current != HEAD:
        raise HTTPException(503, "not ready")  # no detail: anyone may call this
    return {"status": "ready"}
