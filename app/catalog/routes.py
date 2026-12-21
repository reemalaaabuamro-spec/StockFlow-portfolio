from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.auth.models import Membership
from app.auth.security import current_membership, require_role
from app.catalog.models import Product
from app.catalog.suppliers import find_supplier
from app.db import get_db

router = APIRouter(prefix="/products", tags=["catalog"])


class ProductIn(BaseModel):
    # "forbid" rejects unknown fields, such as organization_id sent by a client.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    # PUT replaces the whole product: leaving this out removes the supplier.
    supplier_id: int | None = None


class SupplierRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    deleted: bool  # the name stays on the product after the supplier was deleted


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku: str
    name: str
    price: Decimal
    supplier: SupplierRef | None


def check_supplier(db: Session, membership: Membership, supplier_id: int | None, current: int | None = None):
    """The supplier must be a live one of this company. Keeping the one the product already has is
    always allowed, so a product whose supplier was deleted can still be edited."""
    if supplier_id is None or supplier_id == current:
        return
    if find_supplier(db, membership.organization_id, supplier_id) is None:
        raise HTTPException(422, "Supplier not found")  # the same answer for another company's id


@router.post("", response_model=ProductOut, status_code=201)
def create_product(
    data: ProductIn,
    membership: Membership = Depends(require_role("admin", "manager")),
    db: Session = Depends(get_db),
):
    check_supplier(db, membership, data.supplier_id)
    product = Product(organization_id=membership.organization_id, **data.model_dump())
    db.add(product)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "SKU already exists")
    return product


def like_pattern(text: str) -> str:
    """Matches the text anywhere. A % or _ typed by the user is a letter, not a wildcard."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("", response_model=list[ProductOut])
def list_products(
    q: str | None = Query(None, max_length=100, description="Part of the name or of the SKU, any case"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    query = (
        select(Product)
        .options(joinedload(Product.supplier))
        .where(Product.organization_id == membership.organization_id, Product.deleted_at.is_(None))
        .order_by(Product.id)
        .limit(limit)
        .offset(offset)
    )
    if q and q.strip():
        pattern = like_pattern(q.strip())
        # ILIKE on the columns themselves; no index helps it, and none is needed yet (ADR 0015).
        query = query.where(or_(Product.name.ilike(pattern, escape="\\"), Product.sku.ilike(pattern, escape="\\")))
    return db.scalars(query).unique().all()


def find_product(db: Session, membership: Membership, product_id: int) -> Product:
    """Tenant filter lives in the query itself: another company's id is simply "not found"."""
    product = db.scalar(
        select(Product).options(joinedload(Product.supplier)).where(
            Product.id == product_id,
            Product.organization_id == membership.organization_id,
            Product.deleted_at.is_(None),
        )
    )
    if product is None:
        raise HTTPException(404, "Product not found")
    return product


@router.get("/{product_id}", response_model=ProductOut)
def get_product(
    product_id: int,
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    return find_product(db, membership, product_id)


@router.put("/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int,
    data: ProductIn,
    membership: Membership = Depends(require_role("admin", "manager")),
    db: Session = Depends(get_db),
):
    product = find_product(db, membership, product_id)
    check_supplier(db, membership, data.supplier_id, current=product.supplier_id)
    for field, value in data.model_dump().items():
        setattr(product, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "SKU already exists")
    return product


@router.delete("/{product_id}", status_code=204)
def delete_product(
    product_id: int,
    membership: Membership = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    find_product(db, membership, product_id).deleted_at = datetime.now(timezone.utc)
    db.commit()
