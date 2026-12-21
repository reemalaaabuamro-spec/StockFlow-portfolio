"""The companies a business buys from. A product may name one; nothing else depends on it."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.models import Membership
from app.auth.security import current_membership, require_role
from app.catalog.models import Supplier
from app.db import get_db

router = APIRouter(prefix="/suppliers", tags=["catalog"])


class SupplierIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, min_length=1, max_length=40)


class SupplierOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str | None
    phone: str | None


def find_supplier(db: Session, organization_id: int, supplier_id: int) -> Supplier | None:
    """A live supplier of this company. Another company's, a deleted one and a made-up id all give None."""
    return db.scalar(
        select(Supplier).where(
            Supplier.id == supplier_id,
            Supplier.organization_id == organization_id,
            Supplier.deleted_at.is_(None),
        )
    )


def get_supplier(db: Session, membership: Membership, supplier_id: int) -> Supplier:
    supplier = find_supplier(db, membership.organization_id, supplier_id)
    if supplier is None:
        raise HTTPException(404, "Supplier not found")
    return supplier


@router.post("", response_model=SupplierOut, status_code=201)
def create_supplier(
    data: SupplierIn,
    membership: Membership = Depends(require_role("admin", "manager")),
    db: Session = Depends(get_db),
):
    supplier = Supplier(organization_id=membership.organization_id, **data.model_dump())
    db.add(supplier)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Supplier name already exists")
    return supplier


@router.get("", response_model=list[SupplierOut])
def list_suppliers(
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    query = (
        select(Supplier)
        .where(Supplier.organization_id == membership.organization_id, Supplier.deleted_at.is_(None))
        .order_by(Supplier.name, Supplier.id)
        .limit(limit)
        .offset(offset)
    )
    return db.scalars(query).all()


@router.get("/{supplier_id}", response_model=SupplierOut)
def read_supplier(
    supplier_id: int,
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    return get_supplier(db, membership, supplier_id)


@router.put("/{supplier_id}", response_model=SupplierOut)
def update_supplier(
    supplier_id: int,
    data: SupplierIn,
    membership: Membership = Depends(require_role("admin", "manager")),
    db: Session = Depends(get_db),
):
    supplier = get_supplier(db, membership, supplier_id)
    for field, value in data.model_dump().items():
        setattr(supplier, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Supplier name already exists")
    return supplier


@router.delete("/{supplier_id}", status_code=204)
def delete_supplier(
    supplier_id: int,
    membership: Membership = Depends(require_role("admin", "manager")),
    db: Session = Depends(get_db),
):
    """Soft delete: its products keep showing the name (marked deleted), and the name can be used again."""
    get_supplier(db, membership, supplier_id).deleted_at = datetime.now(timezone.utc)
    db.commit()
