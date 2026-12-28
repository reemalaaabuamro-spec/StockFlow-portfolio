"""What machines ask: is the process alive, can it work, and how is it doing."""

import hmac
import os

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.security import bearer
from app.container import head_revision
from app.db import get_db
from app.imports.models import ImportJob
from app.observe import registry
from app.payments.models import PaymentAttempt, PaymentCircuit
from app.shipping.models import OutboxMessage, Shipment

router = APIRouter(tags=["health"])
HEAD = head_revision()

# What waits for a worker: the time it started waiting, and what "waiting" means.
QUEUES = {
    "payments": (PaymentAttempt.created_at, PaymentAttempt.status.in_(("pending", "sent"))),
    "shipping": (Shipment.queued_at, Shipment.status.in_(("pending", "sent"))),
    "notifications": (OutboxMessage.queued_at, OutboxMessage.sent_at.is_(None) & OutboxMessage.gave_up_at.is_(None)),
    "imports": (ImportJob.created_at, ImportJob.status.in_(("queued", "running"))),
}
CIRCUITS = {1: "payment", 2: "shipping"}


@router.get("/health")
def health():
    """The process answers. Nothing else is checked: restarting it would not repair a database."""
    return {"status": "ok"}


@router.get("/ready")
def ready(db: Session = Depends(get_db)):
    """The database answers and its schema is the one this code expects: requests may be sent here."""
    try:
        current = db.scalar(text("SELECT version_num FROM alembic_version"))
    except SQLAlchemyError:
        current = None
    if current != HEAD:
        raise HTTPException(503, "not ready")  # no detail: anyone may call this
    return {"status": "ready"}


@router.get("/metrics", response_class=Response)
def metrics(credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)):
    """For Prometheus. The numbers cover all companies, so no user may read them: only who has METRICS_TOKEN."""
    expected = os.environ.get("METRICS_TOKEN", "")
    if not expected:
        raise HTTPException(404, "Not Found")
    if credentials is None or not hmac.compare_digest(credentials.credentials.encode(), expected.encode()):
        raise HTTPException(401, "Invalid or missing token")
    # Asked of the database now, not counted by the workers: a stopped worker would report nothing at all.
    now = CollectorRegistry()
    depth = Gauge("stockflow_queue_depth", "Jobs waiting for a worker or being worked on", ["queue"], registry=now)
    age = Gauge("stockflow_queue_oldest_seconds", "How long the oldest of them has waited", ["queue"], registry=now)
    for name, (since, waiting) in QUEUES.items():
        count, oldest = db.execute(
            select(func.count(), func.extract("epoch", func.now() - func.min(since))).where(waiting)
        ).one()
        depth.labels(name).set(count)
        age.labels(name).set(max(float(oldest or 0), 0))
    paused = Gauge("stockflow_circuit_open", "1: calls to this provider are paused", ["provider"], registry=now)
    opened = dict(db.execute(select(PaymentCircuit.id, PaymentCircuit.opened_at)).all())
    for number, name in CIRCUITS.items():
        paused.labels(name).set(opened.get(number) is not None)
    return Response(generate_latest(registry) + generate_latest(now), media_type=CONTENT_TYPE_LATEST)
