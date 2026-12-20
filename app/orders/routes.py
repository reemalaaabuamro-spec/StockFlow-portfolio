import hashlib
import json
import math
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from psycopg.errors import LockNotAvailable
from sqlalchemy import DateTime, cast, func, literal, select, text, tuple_, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth.models import Membership
from app.auth.security import current_membership, require_role
from app.catalog.models import Product
from app.audit.models import AuditLog
from app.db import get_db
from app.inventory import service as inventory
from app.inventory.models import Warehouse
from app.orders.cursor import Cursor, decode
from app.orders.models import IdempotencyKey, Order, OrderItem
from app.payments import service as payments
from app.payments import circuit, provider
from app.payments.models import PaymentAttempt, PaymentConflict
from app.shipping.models import Shipment

router = APIRouter(prefix="/orders", tags=["orders"])

# How long a retry waits for the first attempt with the same key. Normal orders take milliseconds;
# 5 s is below typical client timeouts and below the connection-pool timeout (30 s).
IDEMPOTENCY_WAIT_MS = 5000


class ItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    quantity: int = Field(gt=0, le=10_000)


class OrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    warehouse_id: int
    payment_token: str = Field(min_length=1, max_length=100)  # a fake card token, never card data
    items: list[ItemIn] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def no_duplicate_products(self):
        ids = [item.product_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("a product may appear only once per order")
        return self


def request_hash(data: OrderIn) -> str:
    """Same content = same hash, whatever the order of the items in the JSON."""
    canonical = {
        "warehouse_id": data.warehouse_id,
        "payment_token": data.payment_token,
        "items": sorted(({"p": i.product_id, "q": i.quantity} for i in data.items), key=lambda i: i["p"]),
    }
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()


def claim_key(db: Session, org_id: int, key: str, digest: str) -> dict | None:
    """Try to become the one request that owns this key.

    Returns None when we own it (go ahead and create the order), or the stored response when the
    key was already used with the same content. The INSERT ... ON CONFLICT waits if another
    transaction holds the same key uncommitted, so two simultaneous attempts run one after
    the other: the second sees the first one's committed result.
    """
    # Applies to this transaction only; reset below so stock row locks are not affected.
    db.execute(text(f"SET LOCAL lock_timeout = {int(IDEMPOTENCY_WAIT_MS)}"))
    try:
        inserted = db.scalar(
            insert(IdempotencyKey)
            .values(organization_id=org_id, key=key, request_hash=digest)
            .on_conflict_do_nothing(index_elements=["organization_id", "key"])
            .returning(IdempotencyKey.key)
        )
    except OperationalError as error:
        if not isinstance(error.orig, LockNotAvailable):
            raise
        db.rollback()
        raise HTTPException(
            409, "A request with this Idempotency-Key is still being processed", headers={"Retry-After": "1"}
        )
    db.execute(text("SET LOCAL lock_timeout = 0"))
    if inserted is not None:
        return None
    stored = db.scalar(
        select(IdempotencyKey).where(IdempotencyKey.organization_id == org_id, IdempotencyKey.key == key)
    )
    if stored.request_hash != digest:
        raise HTTPException(422, "Idempotency-Key was already used with a different request")
    return stored.response_body


@router.post("", status_code=201)
def create_order(
    data: OrderIn,
    idempotency_key: str = Header(min_length=1, max_length=255),
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    org_id = membership.organization_id
    # Claim the key first, so a retry gets the original answer even if the data changed since.
    replay = claim_key(db, org_id, idempotency_key, request_hash(data))
    if replay is not None:
        return JSONResponse(replay, status_code=201, headers={"Idempotent-Replayed": "true"})
    # After the replay check: an order that already exists is still answered during an outage.
    if wait := circuit.seconds_left(db):
        db.rollback()  # reserve nothing, and do not burn the key
        raise HTTPException(
            503, "Payments are temporarily unavailable, try again shortly",
            headers={"Retry-After": str(math.ceil(wait))},
        )
    warehouse = db.scalar(
        select(Warehouse.id).where(Warehouse.id == data.warehouse_id, Warehouse.organization_id == org_id)
    )
    wanted = {item.product_id: item.quantity for item in data.items}
    products = {
        p.id: p
        for p in db.scalars(
            select(Product).where(
                Product.id.in_(wanted), Product.organization_id == org_id, Product.deleted_at.is_(None)
            )
        )
    }
    if warehouse is None or len(products) != len(wanted):
        db.rollback()  # releases the claimed key: a failed request does not burn it
        raise HTTPException(404, "Warehouse or product not found")

    total = sum(products[pid].price * quantity for pid, quantity in wanted.items())
    # One transaction for the whole order: any failure below undoes every stock change.
    order = Order(
        organization_id=org_id,
        warehouse_id=data.warehouse_id,
        status="payment_pending",
        created_by=membership.user_id,
        total_amount=total,
        item_count=sum(wanted.values()),
    )
    db.add(order)
    db.flush()
    try:
        inventory.reserve(db, org_id, data.warehouse_id, wanted, order.id)
    except inventory.InsufficientStock as error:
        db.rollback()  # also releases the claimed key
        raise HTTPException(409, f"Not enough stock for product {error.product_id}")
    for product_id, quantity in wanted.items():
        product = products[product_id]
        db.add(
            OrderItem(
                order_id=order.id,
                product_id=product_id,
                organization_id=org_id,
                quantity=quantity,
                unit_price=product.price,
                product_sku=product.sku,
                product_name=product.name,
            )
        )
    # Same transaction as the order and the stock. The worker calls the provider later.
    db.add(
        PaymentAttempt(
            organization_id=org_id,
            order_id=order.id,
            reference=f"pay_{uuid.uuid4().hex}",
            amount=total,
            payment_token=data.payment_token,
        )
    )
    result = {"id": order.id, "warehouse_id": order.warehouse_id, "status": order.status}
    db.execute(
        update(IdempotencyKey)
        .where(IdempotencyKey.organization_id == org_id, IdempotencyKey.key == idempotency_key)
        .values(response_body=result)
    )
    db.commit()  # order, stock, movements and the stored answer become visible together
    return result


def find_order(db: Session, organization_id: int, order_id: int) -> Order:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.organization_id == organization_id))
    if order is None:
        raise HTTPException(404, "Order not found")
    return order


def timeline(db: Session, order: Order) -> dict:
    """When each step happened, None if it has not. Cast to the same plain time as created_at."""
    payment = db.execute(
        select(cast(PaymentAttempt.finished_at, DateTime))
        .where(PaymentAttempt.order_id == order.id)
    ).first()
    shipment = db.execute(
        select(cast(Shipment.queued_at, DateTime), cast(Shipment.finished_at, DateTime))
        .where(Shipment.order_id == order.id)
    ).first()
    return {
        "payment_finished_at": payment[0] if payment else None,  # paid, or failed: see status
        "shipping_queued_at": shipment[0] if shipment else None,
        "shipped_at": shipment[1] if shipment else None,
    }


def order_view(db: Session, order: Order) -> dict:
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.product_id))
    return {
        "id": order.id,
        "warehouse_id": order.warehouse_id,
        "status": order.status,
        "total_amount": str(order.total_amount),
        "created_at": order.created_at,
        **timeline(db, order),
        "tracking_number": db.scalar(select(Shipment.tracking_number).where(Shipment.order_id == order.id)),
        "items": [
            {
                "product_id": i.product_id,
                "sku": i.product_sku,
                "name": i.product_name,
                "quantity": i.quantity,
                "unit_price": str(i.unit_price),
            }
            for i in items
        ],
    }


OrderStatus = Literal[
    "payment_pending", "paid", "payment_failed", "payment_review", "payment_conflict",
    "shipping_pending", "shipped", "shipping_review",
]


@router.get("")
def list_orders(
    status: OrderStatus | None = None,
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = Query(None, max_length=300),
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    """Newest first. Send next_cursor back to get the following page; null means there is none.
    Items are not included, see GET /orders/{id}."""
    query = select(
        Order.id, Order.status, Order.total_amount, Order.item_count, Order.created_by, Order.created_at
    ).where(Order.organization_id == membership.organization_id)
    if status is not None:
        query = query.where(Order.status == status)
    if cursor is not None:
        last = decode(cursor, status)
        # A row comparison: older, or the same time and a smaller id. The index can jump to it.
        query = query.where(tuple_(Order.created_at, Order.id) < tuple_(last.at, last.id))
    # One more than asked for: its presence says whether another page exists.
    rows = db.execute(query.order_by(Order.created_at.desc(), Order.id.desc()).limit(limit + 1)).all()
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = Cursor(at=rows[-1].created_at, id=rows[-1].id, status=status).encode()
    items = [{**row._mapping, "total_amount": str(row.total_amount)} for row in rows]
    return {"items": items, "next_cursor": next_cursor}


# The statuses that wait for a person. Both are in the partial index ix_orders_org_status_rare.
REVIEW_STATUSES = ("payment_review", "shipping_review")


@router.get("/summary")  # before /{order_id}, or "summary" would be read as an id
def summary(
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    """What needs a person. Other statuses are not counted: they have no index, so counting them
    would read every order of the company."""
    organization_id = membership.organization_id
    counts = dict(
        db.execute(
            select(Order.status, func.count())
            .where(
                Order.organization_id == organization_id,
                # Written into the SQL, so the planner can match them to the partial index.
                Order.status.in_([literal(s, literal_execute=True) for s in REVIEW_STATUSES]),
            )
            .group_by(Order.status)
        ).all()
    )
    open_conflicts = None  # conflicts are for admins, like GET /payment-conflicts
    if membership.role == "admin":
        open_conflicts = db.scalar(
            select(func.count())
            .select_from(PaymentConflict)
            .where(PaymentConflict.organization_id == organization_id, PaymentConflict.closed_at.is_(None))
        )
    return {**{status: counts.get(status, 0) for status in REVIEW_STATUSES}, "open_conflicts": open_conflicts}


@router.get("/{order_id}")
def get_order(
    order_id: int,
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    """The client polls this until the status is no longer payment_pending."""
    return order_view(db, find_order(db, membership.organization_id, order_id))


class ResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["paid", "failed"]


@router.post("/{order_id}/resolve")
def resolve_order(
    order_id: int,
    data: ResolveIn,
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """A person closes an order in payment_review, but only with the provider's agreement."""
    organization_id = membership.organization_id
    find_order(db, organization_id, order_id)
    waiting = select(PaymentAttempt).where(
        PaymentAttempt.organization_id == organization_id,
        PaymentAttempt.order_id == order_id,
        PaymentAttempt.status == "needs_review",
    )
    attempt = db.scalar(waiting)
    if attempt is None:
        raise HTTPException(409, "Order is not waiting for review")
    reference = attempt.reference
    db.rollback()  # no transaction or connection held during the provider call

    answer = provider.status(reference) if data.outcome == "paid" else provider.void(reference)
    if answer in (None, "unavailable"):
        raise HTTPException(503, "Payment provider did not answer, try again later")
    if data.outcome == "paid" and answer != "succeeded":
        raise HTTPException(409, f"The provider does not report a successful charge ({answer})")
    if data.outcome == "failed" and answer != "voided":
        raise HTTPException(409, "The charge succeeded; resolve the order as paid")

    attempt = db.scalar(waiting.with_for_update())
    if attempt is None:  # another admin was faster
        raise HTTPException(409, "Order is not waiting for review")
    payments.finish(db, attempt, "succeeded" if data.outcome == "paid" else "voided")
    db.commit()
    return order_view(db, find_order(db, organization_id, order_id))


class RetryShippingIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    note: str = Field(min_length=1, max_length=2000)


@router.post("/{order_id}/shipping/retry")
def retry_shipping(
    order_id: int,
    data: RetryShippingIn,
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    """Puts a shipment from manual review back in the queue. The worker looks it up before creating."""
    organization_id = membership.organization_id
    find_order(db, organization_id, order_id)
    shipment = db.scalar(
        select(Shipment)
        .where(
            Shipment.organization_id == organization_id,
            Shipment.order_id == order_id,
            Shipment.status == "needs_review",
        )
        .with_for_update()
    )
    if shipment is None:
        raise HTTPException(409, "Shipment is not waiting for review")
    shipment.status, shipment.tries = "sent", 0
    shipment.queued_at = shipment.next_run_at = func.now()
    order = db.get(Order, order_id, with_for_update=True)
    if order.status == "shipping_review":
        order.status = "shipping_pending"
    db.add(
        AuditLog(
            organization_id=organization_id,
            user_id=membership.user_id,
            action="shipment.retried",
            entity_id=shipment.id,
            note=data.note,
        )
    )
    db.commit()
    return order_view(db, find_order(db, organization_id, order_id))
