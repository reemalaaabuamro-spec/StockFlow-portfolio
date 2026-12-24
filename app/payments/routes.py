from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.audit.models import AuditLog
from app.auth.models import Membership, User
from app.auth.security import require_role
from app.db import get_db
from app.inventory import service as inventory
from app.inventory.models import Stock
from app.orders.models import Order, OrderItem
from app.payments import webhooks
from app.payments.models import PaymentAttempt, PaymentConflict
from app.shipping.models import Shipment
from app.shipping.service import announce_shipped, queue_shipment

router = APIRouter(tags=["payments"])

CLOSE_ACTION = "payment_conflict.closed"
DECIDE_ACTION = "payment_conflict.decided"  # a conflict closed before decisions existed (ADR 0020)
HOLDS_ORDER = ("succeeded_after_failure", "declined_after_success")  # these set the order to payment_conflict
# declined_after_success + continue: the order goes back to where its shipment says it is
STATUS_OF_SHIPMENT = {"pending": "paid", "sent": "shipping_pending", "needs_review": "shipping_review", "created": "shipped"}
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
        "decision": conflict.decision,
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
    # Required when the conflict holds its order, refused for an amount mismatch (ADR 0020).
    decision: Literal["continue", "cancel"] | None = None


def _order_items(db: Session, order: Order) -> dict[int, int]:
    return dict(db.execute(select(OrderItem.product_id, OrderItem.quantity).where(OrderItem.order_id == order.id)).all())


def _restart_shipping_limit(shipment: Shipment | None) -> None:
    """The 24-hour shipping limit counts from queued_at: the hold is not the shipment's fault."""
    if shipment is not None and shipment.status == "pending":
        shipment.queued_at = shipment.next_run_at = func.now()


def _decide(db: Session, conflict: PaymentConflict, decision: str) -> None:
    """Move the held order. Locks: shipment, then order, then stock: the order every other writer uses."""
    shipment = db.scalar(select(Shipment).where(Shipment.order_id == conflict.order_id).with_for_update())
    order = db.get(Order, conflict.order_id)
    if conflict.reason == "succeeded_after_failure":
        new_status = "paid" if decision == "continue" else "payment_failed"
    elif decision == "continue":
        new_status = STATUS_OF_SHIPMENT[shipment.status]
    elif shipment.status == "needs_review":
        raise HTTPException(409, "The shipment is waiting for a shipping review. Resolve that review first, then decide.")
    elif shipment.status != "pending":
        raise HTTPException(409, "The goods may already be at the shipping provider, so the order cannot be cancelled here.")
    else:
        new_status = "payment_failed"

    # Conditional: if anything moved the order first, this changes no row and nothing is decided twice.
    moved = db.scalar(
        update(Order)
        .where(Order.id == order.id, Order.status == "payment_conflict")
        .values(status=new_status)
        .returning(Order.id)
    )
    if moved is None:
        raise HTTPException(409, "The order is no longer held by this conflict. Reload to see what changed.")

    if conflict.reason == "succeeded_after_failure" and decision == "continue":
        # The failure gave the stock back, so it is taken again; it may have been sold meanwhile.
        try:
            inventory.reserve(db, order.organization_id, order.warehouse_id, _order_items(db, order), order.id)
        except inventory.InsufficientStock as error:
            raise HTTPException(
                409, f"Not enough stock of product {error.product_id} to continue. Receive stock or cancel the order."
            )
        queue_shipment(db, order)
    elif conflict.reason == "declined_after_success" and decision == "cancel":
        inventory.release(db, order.organization_id, order.warehouse_id, _order_items(db, order), order.id)
        shipment.status = "cancelled"  # the worker reads the shipment, not the order
    elif new_status == "shipped":
        announce_shipped(db, order)  # the worker recorded the shipment while the order was held, and told nobody
    else:
        _restart_shipping_limit(shipment)


@router.post("/payment-conflicts/{conflict_id}/close")
def close_conflict(
    conflict_id: int,
    data: CloseIn,
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    found = db.scalar(
        select(PaymentConflict.attempt_id).where(
            PaymentConflict.id == conflict_id, PaymentConflict.organization_id == membership.organization_id
        )
    )
    if found is None:
        raise HTTPException(404, "Conflict not found")
    # The attempt first, as the webhook does: whoever holds it is the only one changing this payment,
    # so the conflict read after it is the latest (a second admin waits here, then sees it closed).
    db.scalar(select(PaymentAttempt.id).where(PaymentAttempt.id == found).with_for_update())
    conflict = db.scalar(select(PaymentConflict).where(PaymentConflict.id == conflict_id))

    holds = conflict.reason in HOLDS_ORDER
    if holds and data.decision is None:
        raise HTTPException(422, "Choose continue or cancel: this conflict holds its order")
    if not holds and data.decision is not None:
        raise HTTPException(422, "This conflict does not hold its order, so there is nothing to decide")
    # Closed before decisions existed: it may still be decided once. If its order moved on since, the
    # conditional update in _decide refuses it.
    late = conflict.closed_at is not None and conflict.decision is None and holds
    if conflict.closed_at is not None and not late:
        raise HTTPException(409, "Conflict is already closed")
    other = db.scalar(
        select(PaymentConflict.id).where(
            PaymentConflict.order_id == conflict.order_id,
            PaymentConflict.id != conflict.id,
            PaymentConflict.closed_at.is_(None),
        )
    )
    if holds and other is not None:
        raise HTTPException(409, f"Order #{conflict.order_id} has another open conflict (#{other}). Close that one first.")

    if holds:
        _decide(db, conflict, data.decision)
        conflict.decision = data.decision
    else:  # a wrong amount never moves the order, but its shipment waited for this
        _restart_shipping_limit(
            db.scalar(select(Shipment).where(Shipment.order_id == conflict.order_id).with_for_update())
        )
    if not late:
        conflict.closed_at = func.now()
    db.add(
        AuditLog(
            organization_id=membership.organization_id,
            user_id=membership.user_id,
            action=DECIDE_ACTION if late else CLOSE_ACTION,
            entity_id=conflict.id,
            note=f"{data.decision}: {data.note}" if late else data.note,
        )
    )
    db.commit()  # the decision, the order, the stock, the shipment and the audit record are one transaction
    return conflict_view(db, conflict)
