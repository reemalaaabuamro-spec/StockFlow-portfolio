from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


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
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    sku: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # Soft delete: old orders keep pointing at the row, lists and lookups hide it.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
