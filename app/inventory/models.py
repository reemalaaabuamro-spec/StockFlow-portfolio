from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Warehouse(Base):
    __tablename__ = "warehouses"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_warehouses_org_name"),
        UniqueConstraint("organization_id", "id", name="uq_warehouses_org_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(String(200))


class Stock(Base):
    __tablename__ = "stock"
    __table_args__ = (
        UniqueConstraint("warehouse_id", "product_id", name="uq_stock_warehouse_product"),
        UniqueConstraint("organization_id", "id", name="uq_stock_org_id"),
        # GET /stock-movements?product_id=: finds the stock rows of one product without reading the company's stock (ADR 0017).
        Index("ix_stock_org_product", "organization_id", "product_id"),
        # Last line of defence: even buggy code cannot store a negative quantity.
        CheckConstraint("quantity >= 0", name="ck_stock_quantity"),
        # Composite FKs: the database rejects a row that mixes two organizations.
        ForeignKeyConstraint(
            ["organization_id", "warehouse_id"], ["warehouses.organization_id", "warehouses.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "product_id"], ["products.organization_id", "products.id"]
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    warehouse_id: Mapped[int]
    product_id: Mapped[int]
    quantity: Mapped[int]


class StockMovement(Base):
    """Append-only history: stock.quantity must equal the sum of its movements."""

    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint("change <> 0", name="ck_stock_movements_change"),
        # GET /stock-movements: the history of one stock row, newest first (ADR 0017).
        Index("ix_stock_movements_org_stock_id", "organization_id", "stock_id", text("id DESC")),
        ForeignKeyConstraint(["organization_id", "stock_id"], ["stock.organization_id", "stock.id"]),
        ForeignKeyConstraint(["organization_id", "order_id"], ["orders.organization_id", "orders.id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    stock_id: Mapped[int]
    change: Mapped[int]
    reason: Mapped[str] = mapped_column(String(20))
    order_id: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
