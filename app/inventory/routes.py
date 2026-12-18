from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.models import Membership
from app.auth.security import require_role
from app.catalog.models import Product
from app.db import get_db
from app.inventory import service
from app.inventory.models import Warehouse

router = APIRouter(prefix="/warehouses", tags=["inventory"])


class WarehouseIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)


class ReceiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    quantity: int = Field(gt=0, le=1_000_000)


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
