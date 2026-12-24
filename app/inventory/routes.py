from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.models import Membership
from app.auth.security import current_membership, require_role
from app.catalog.models import Product
from app.catalog.routes import like_pattern
from app.db import get_db
from app.inventory import service
from app.inventory.models import Stock, Warehouse

router = APIRouter(prefix="/warehouses", tags=["inventory"])


class WarehouseIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)


class ReceiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    quantity: int = Field(gt=0, le=1_000_000)


@router.get("")
def list_warehouses(
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(Warehouse.id, Warehouse.name)
        .where(Warehouse.organization_id == membership.organization_id)
        .order_by(Warehouse.id)
        .limit(limit)
        .offset(offset)
    )
    return [dict(row._mapping) for row in rows]


@router.get("/{warehouse_id}/stock")
def list_stock(
    warehouse_id: int,
    q: str | None = Query(None, max_length=100, description="Part of the name or of the SKU, any case"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    """Every live product of the company with its quantity here; 0 if it was never received."""
    org_id = membership.organization_id
    found = db.scalar(
        select(Warehouse.id).where(Warehouse.id == warehouse_id, Warehouse.organization_id == org_id)
    )
    if found is None:
        raise HTTPException(404, "Warehouse not found")
    query = (
        select(Product.id, Product.sku, Product.name, Product.price, func.coalesce(Stock.quantity, 0))
        .outerjoin(Stock, (Stock.product_id == Product.id) & (Stock.warehouse_id == warehouse_id))
        .where(Product.organization_id == org_id, Product.deleted_at.is_(None))
        .order_by(Product.id)
        .limit(limit)
        .offset(offset)
    )
    if q and q.strip():
        pattern = like_pattern(q.strip())  # the same search as GET /products (ADR 0015)
        query = query.where(or_(Product.name.ilike(pattern, escape="\\"), Product.sku.ilike(pattern, escape="\\")))
    return [
        {"product_id": product_id, "sku": sku, "name": name, "price": str(price), "quantity": quantity}
        for product_id, sku, name, price, quantity in db.execute(query)
    ]


@router.post("", status_code=201)
def create_warehouse(
    data: WarehouseIn,
    membership: Membership = Depends(require_role("admin", "manager")),
    db: Session = Depends(get_db),
):
    warehouse = Warehouse(organization_id=membership.organization_id, name=data.name)
    db.add(warehouse)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Warehouse name already exists")
    return {"id": warehouse.id, "name": warehouse.name}


@router.post("/{warehouse_id}/receive")
def receive_stock(
    warehouse_id: int,
    data: ReceiveIn,
    membership: Membership = Depends(require_role("admin", "manager")),
    db: Session = Depends(get_db),
):
    org_id = membership.organization_id
    warehouse = db.scalar(
        select(Warehouse.id).where(Warehouse.id == warehouse_id, Warehouse.organization_id == org_id)
    )
    product = db.scalar(
        select(Product.id).where(
            Product.id == data.product_id,
            Product.organization_id == org_id,
            Product.deleted_at.is_(None),
        )
    )
    if warehouse is None or product is None:
        raise HTTPException(404, "Warehouse or product not found")
    quantity = service.receive(db, org_id, warehouse_id, data.product_id, data.quantity)
    db.commit()
    return {"warehouse_id": warehouse_id, "product_id": data.product_id, "quantity": quantity}
