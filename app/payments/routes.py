from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.models import AuditLog
from app.auth.models import Membership, User
from app.auth.security import require_role
from app.db import get_db
from app.inventory.models import Stock
from app.orders.models import Order, OrderItem
from app.payments import webhooks
from app.payments.models import PaymentAttempt, PaymentConflict
from app.shipping.models import Shipment

router = APIRouter(tags=["payments"])

CLOSE_ACTION = "payment_conflict.closed"
MAX_WEBHOOK_BYTES = 10_000


async def raw_body(request: Request) -> bytes:
    """The signature covers the exact bytes, so they are read before any JSON parsing."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_WEBHOOK_BYTES:
            raise HTTPException(413, "Body too large")
    return body


@router.post("/webhooks/payments")
def payment_webhook(
    body: bytes = Depends(raw_body),
    x_webhook_timestamp: str = Header(""),
    x_webhook_signature: str = Header(""),
):
    key = webhooks.secret()
    if key is None:
        raise HTTPException(503, "Webhooks are not configured")
    if not webhooks.is_authentic(key, x_webhook_timestamp, x_webhook_signature, body):
        raise HTTPException(401, "Invalid signature")
    try:
        event = webhooks.Event.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "Invalid event")
    try:
        return {"result": webhooks.apply(event)}
    except webhooks.UnknownReference:
        webhooks.log.error("webhook for unknown reference %s", event.reference)
        raise HTTPException(404, "Unknown reference")


def conflict_view(db: Session, conflict: PaymentConflict) -> dict:
    attempt = db.get(PaymentAttempt, conflict.attempt_id)
    order = db.get(Order, conflict.order_id)
    closing = db.scalar(
        select(AuditLog).where(
            AuditLog.organization_id == conflict.organization_id,
            AuditLog.action == CLOSE_ACTION,
            AuditLog.entity_id == conflict.id,
        )
    )
    shipment = db.scalar(select(Shipment).where(Shipment.order_id == order.id))
    items = db.execute(
        select(OrderItem.product_id, OrderItem.quantity, func.coalesce(Stock.quantity, 0))
        .outerjoin(Stock, (Stock.product_id == OrderItem.product_id) & (Stock.warehouse_id == order.warehouse_id))
        .where(OrderItem.order_id == order.id)
        .order_by(OrderItem.product_id)
    ).all()
    return {
        "id": conflict.id,
        "order_id": order.id,
        "order_status": order.status,
        "created_by": db.get(User, order.created_by).email,  # there is no customer record yet
        "reason": conflict.reason,
        "amount": str(attempt.amount),
        "claimed_outcome": conflict.claimed_outcome,
        "claimed_amount": str(conflict.claimed_amount),
        "reference": attempt.reference,
        "attempt_status": attempt.status,
        "settled_at": attempt.finished_at,  # for a voided attempt: the void time
        "webhook_at": conflict.created_at,
        # tells the admin whether the goods already left
        "shipment": None
        if shipment is None
        else {"status": shipment.status, "tracking_number": shipment.tracking_number},
        "items": [{"product_id": p, "quantity": q, "available": a} for p, q, a in items],
        "closed": None
        if closing is None
        else {"by": db.get(User, closing.user_id).email, "at": closing.created_at, "note": closing.note},
    }


@router.get("/payment-conflicts")
def list_conflicts(
    open_only: bool = True,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    query = select(PaymentConflict).where(PaymentConflict.organization_id == membership.organization_id)
    if open_only:
        query = query.where(PaymentConflict.closed_at.is_(None))
    rows = db.scalars(query.order_by(PaymentConflict.id).limit(limit).offset(offset))
    return [conflict_view(db, row) for row in rows]


class CloseIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    note: str = Field(min_length=1, max_length=2000)


@router.post("/payment-conflicts/{conflict_id}/close")
def close_conflict(
    conflict_id: int,
    data: CloseIn,
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    conflict = db.scalar(
        select(PaymentConflict)
        .where(PaymentConflict.id == conflict_id, PaymentConflict.organization_id == membership.organization_id)
        .with_for_update()
    )
    if conflict is None:
        raise HTTPException(404, "Conflict not found")
    if conflict.closed_at is not None:
        raise HTTPException(409, "Conflict is already closed")
    conflict.closed_at = func.now()
    db.add(
        AuditLog(
            organization_id=membership.organization_id,
            user_id=membership.user_id,
            action=CLOSE_ACTION,
            entity_id=conflict.id,
            note=data.note,
        )
    )
    db.commit()  # the closing and its audit record are one transaction
    return conflict_view(db, conflict)
