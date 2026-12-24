"""Calls from the provider to us: verify, apply once, never move stock on a contradiction."""

import logging
import os
import time
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import engine
from app.orders.models import Order
from app.payments import service
from app.payments.models import PaymentAttempt, PaymentConflict, WebhookEvent
from app.payments.signing import is_signature_valid

log = logging.getLogger("stockflow.payments")

UNSETTLED = ("pending", "sent", "needs_review")


class Event(BaseModel):
    event_id: str = Field(min_length=1, max_length=100)
    reference: str = Field(min_length=1, max_length=64)
    outcome: Literal["succeeded", "declined"]
    amount: Decimal = Field(ge=0, max_digits=20, decimal_places=2)


class UnknownReference(Exception):
    pass


def secret() -> str | None:
    value = os.environ.get("PAYMENT_WEBHOOK_SECRET", "")
    return value if len(value) >= 32 else None


def tolerance_seconds() -> float:
    # ASSUMPTION to check in a real provider's docs: every redelivery is signed with a new timestamp.
    return float(os.environ.get("PAYMENT_WEBHOOK_TOLERANCE_SECONDS", "300"))


def is_authentic(key: str, timestamp: str, signature: str, body: bytes) -> bool:
    """The timestamp is inside the signature, so an old genuine request cannot be given a fresh one."""
    if not (timestamp.isascii() and timestamp.isdigit()):
        return False
    if abs(time.time() - int(timestamp)) > tolerance_seconds():
        return False
    return is_signature_valid(key, timestamp, signature, body)


def apply(event: Event) -> str:
    """One transaction: remember the event AND act on it. A crash loses neither or both."""
    with Session(engine) as db:
        attempt_id = db.scalar(select(PaymentAttempt.id).where(PaymentAttempt.reference == event.reference))
        if attempt_id is None:
            raise UnknownReference()
        # Waits if the same event is being processed right now, then finds it already there.
        new = db.scalar(
            insert(WebhookEvent)
            .values(event_id=event.event_id, reference=event.reference, outcome=event.outcome)
            .on_conflict_do_nothing()
            .returning(WebhookEvent.event_id)
        )
        if new is None:
            return "duplicate"
        # Same lock order as the worker: attempt, then order, then stock.
        attempt = db.scalar(select(PaymentAttempt).where(PaymentAttempt.id == attempt_id).with_for_update())
        result = _decide(db, attempt, event)
        db.commit()
        return result


def _decide(db: Session, attempt: PaymentAttempt, event: Event) -> str:
    if event.amount != attempt.amount:
        return _conflict(db, attempt, event, "amount_mismatch", mark_order=False)
    if attempt.status in UNSETTLED:
        service.finish(db, attempt, event.outcome)  # the same function the worker uses
        return "settled"
    if event.outcome == "succeeded" and attempt.status in ("voided", "declined"):
        return _conflict(db, attempt, event, "succeeded_after_failure", mark_order=True)
    if event.outcome == "declined" and attempt.status == "succeeded":
        return _conflict(db, attempt, event, "declined_after_success", mark_order=True)
    return "already settled"


def _conflict(db: Session, attempt: PaymentAttempt, event: Event, reason: str, mark_order: bool) -> str:
    if mark_order:
        # The provider may repeat its answer under a new event id. The table keeps one conflict per reason, so once
        # it was decided, holding the order again would leave nothing open to close. Read under the attempt lock,
        # which the closing takes too.
        decided = db.scalar(
            select(PaymentConflict.decision).where(
                PaymentConflict.attempt_id == attempt.id, PaymentConflict.reason == reason
            )
        )
        if decided is not None:
            log.warning("repeated %s for order %s, already decided (%s)", reason, attempt.order_id, decided)
            return "already decided"
    log.error("PAYMENT CONFLICT %s: order %s, reference %s", reason, attempt.order_id, attempt.reference)
    if mark_order:
        db.get(Order, attempt.order_id, with_for_update=True).status = "payment_conflict"
    db.execute(
        insert(PaymentConflict)
        .values(
            organization_id=attempt.organization_id,
            order_id=attempt.order_id,
            attempt_id=attempt.id,
            reason=reason,
            claimed_outcome=event.outcome,
            claimed_amount=event.amount,
        )
        .on_conflict_do_nothing(constraint="uq_payment_conflicts_attempt_reason")
    )
    return "conflict"
