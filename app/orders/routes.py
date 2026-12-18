from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.models import Membership
from app.auth.security import current_membership
from app.catalog.models import Product
from app.db import get_db
from app.inventory import service as inventory
from app.inventory.models import Warehouse
from app.orders.models import Order, OrderItem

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


@router.post("", status_code=201)
def create_order(
    data: OrderIn,
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    org_id = membership.organization_id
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
        db.rollback()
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
    db.commit()
    return {"id": order.id, "warehouse_id": order.warehouse_id, "status": order.status}
