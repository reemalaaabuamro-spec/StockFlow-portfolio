from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_orders_org_id"),
        # GET /orders: one company's orders, already in the order the list returns them.
        Index("ix_orders_org_created_id", "organization_id", "created_at", "id"),
        # Status filter, only the rare ones that wait for a person (ADR 0011).
        Index(
            "ix_orders_org_status_rare", "organization_id", "status", "created_at", "id",
            postgresql_where=text("status IN ('payment_conflict', 'payment_review', 'shipping_review')"),
        ),
        CheckConstraint(
            "status IN ('payment_pending', 'paid', 'payment_failed', 'payment_review', 'payment_conflict', "
            "'shipping_pending', 'shipped', 'shipping_review')",
            name="ck_orders_status"
        ),
        ForeignKeyConstraint(
            ["organization_id", "warehouse_id"], ["warehouses.organization_id", "warehouses.id"]
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    warehouse_id: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Copied at purchase time (order items never change), so the list does not add them up each time.
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    item_count: Mapped[int]  # pieces, not lines
    request_id: Mapped[str | None] = mapped_column(String(64))  # who asked: follows the order into the workers' logs


class OrderItem(Base):
    """product_sku, product_name and unit_price are copies taken at purchase time,
    so later edits or deletion of the product never change an old order."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        CheckConstraint("unit_price >= 0", name="ck_order_items_price"),
        ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["orders.organization_id", "orders.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "product_id"], ["products.organization_id", "products.id"]
        ),
    )

    order_id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    product_sku: Mapped[str] = mapped_column(String(64))
    product_name: Mapped[str] = mapped_column(String(200))


class IdempotencyKey(Base):
    """One row per client-chosen key. Same key + same request hash = replay the stored answer."""

    __tablename__ = "idempotency_keys"

    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    response_body: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
