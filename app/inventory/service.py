"""The only code allowed to change stock quantities (orders call these functions)."""

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.inventory.models import Stock, StockMovement


class InsufficientStock(Exception):
    def __init__(self, product_id: int):
        self.product_id = product_id


def reserve(db: Session, organization_id: int, warehouse_id: int, items: dict[int, int], order_id: int):
    """Take stock for an order. The caller owns the transaction and rolls back on error.

    One atomic UPDATE per product: the check (quantity >= wanted) and the decrement happen
    in a single statement, so two buyers can never both pass the check for the last item.
    Products are processed in id order so two orders never wait on each other in a cycle
    (row locks are held until the transaction ends).
    """
    for product_id in sorted(items):
        wanted = items[product_id]
        stock_id = db.scalar(
            update(Stock)
            .where(
                Stock.organization_id == organization_id,
                Stock.warehouse_id == warehouse_id,
                Stock.product_id == product_id,
                Stock.quantity >= wanted,
            )
            .values(quantity=Stock.quantity - wanted)
            .returning(Stock.id)
        )
        if stock_id is None:
            raise InsufficientStock(product_id)
        db.add(
            StockMovement(
                organization_id=organization_id,
                stock_id=stock_id,
                change=-wanted,
                reason="order",
                order_id=order_id,
            )
        )


def receive(db: Session, organization_id: int, warehouse_id: int, product_id: int, quantity: int):
    """Add stock, creating the stock row on first receipt (atomic upsert)."""
    stock_id = db.scalar(
        insert(Stock)
        .values(
            organization_id=organization_id,
            warehouse_id=warehouse_id,
            product_id=product_id,
            quantity=quantity,
        )
        .on_conflict_do_update(
            constraint="uq_stock_warehouse_product",
            set_={"quantity": Stock.quantity + quantity},
        )
        .returning(Stock.id)
    )
    db.add(StockMovement(organization_id=organization_id, stock_id=stock_id, change=quantity, reason="receipt"))
    return db.scalar(select(Stock.quantity).where(Stock.id == stock_id))


def release(db: Session, organization_id: int, warehouse_id: int, items: dict[int, int], order_id: int):
    """Give back the stock of a failed order. Same product order as reserve, so they cannot deadlock."""
    for product_id in sorted(items):
        stock_id = db.scalar(
            update(Stock)
            .where(
                Stock.organization_id == organization_id,
                Stock.warehouse_id == warehouse_id,
                Stock.product_id == product_id,
            )
            .values(quantity=Stock.quantity + items[product_id])
            .returning(Stock.id)
        )
        db.add(
            StockMovement(
                organization_id=organization_id,
                stock_id=stock_id,
                change=items[product_id],
                reason="release",
                order_id=order_id,
            )
        )
