from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Supplier(Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        # The name is unique among live suppliers only, so a deleted name can be used again.
        Index(
            "uq_suppliers_org_name_live", "organization_id", "name", unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # Target for the composite foreign key from products.
        UniqueConstraint("organization_id", "id", name="uq_suppliers_org_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(40))
    # Soft delete: products keep the name, the supplier leaves lists and cannot be chosen again.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def deleted(self) -> bool:
        return self.deleted_at is not None


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        # SKU is unique among live products only, so a deleted SKU can be reused.
        Index(
            "uq_products_org_sku_live",
            "organization_id",
            "sku",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # Target for composite foreign keys from stock and order_items.
        UniqueConstraint("organization_id", "id", name="uq_products_org_id"),
        CheckConstraint("price >= 0", name="ck_products_price"),
        # The database refuses a supplier of another company (the check is skipped while supplier_id is NULL).
        ForeignKeyConstraint(
            ["organization_id", "supplier_id"], ["suppliers.organization_id", "suppliers.id"],
            name="fk_products_supplier",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    sku: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # Soft delete: old orders keep pointing at the row, lists and lookups hide it.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    supplier_id: Mapped[int | None]
    # Read-only; loaded explicitly where a product is shown (joinedload), never behind anyone's back.
    supplier: Mapped[Supplier | None] = relationship(viewonly=True, lazy="select")
