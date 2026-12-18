import hashlib
import json

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth.models import Membership
from app.auth.security import current_membership
from app.catalog.models import Product
from app.db import get_db
from app.inventory import service as inventory
from app.inventory.models import Warehouse
from app.orders.models import IdempotencyKey, Order, OrderItem

router = APIRouter(prefix="/orders", tags=["orders"])


class ItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    quantity: int = Field(gt=0, le=10_000)


class OrderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    warehouse_id: int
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
    inserted = db.scalar(
        insert(IdempotencyKey)
        .values(organization_id=org_id, key=key, request_hash=digest)
        .on_conflict_do_nothing(index_elements=["organization_id", "key"])
        .returning(IdempotencyKey.key)
    )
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

    # One transaction for the whole order: any failure below undoes every stock change.
    order = Order(
        organization_id=org_id,
        warehouse_id=data.warehouse_id,
        status="confirmed",
        created_by=membership.user_id,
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
    result = {"id": order.id, "warehouse_id": order.warehouse_id, "status": order.status}
    db.execute(
        update(IdempotencyKey)
        .where(IdempotencyKey.organization_id == org_id, IdempotencyKey.key == idempotency_key)
        .values(response_body=result)
    )
    db.commit()  # order, stock, movements and the stored answer become visible together
    return result
