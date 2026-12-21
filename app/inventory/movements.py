"""GET /stock-movements: why did a quantity change? The history of one product or one warehouse.

Exactly one filter. Both would be a different question (one product in one warehouse: that is a
stock row, which has no screen yet), and none would be the whole company's history, which nobody
reads and which only an unbounded scan could answer.
"""

import base64

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.auth.models import Membership
from app.auth.security import current_membership
from app.catalog.models import Product
from app.db import get_db
from app.inventory.models import Stock, StockMovement, Warehouse

router = APIRouter(prefix="/stock-movements", tags=["inventory"])


class Cursor(BaseModel):
    """Where the previous page ended. Opaque to the client; not signed, the company comes from the token,
    so an edited cursor only moves inside one's own history."""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: int = Field(ge=1, le=2**31 - 1)  # id of the last movement of the page; the next page is older
    scope: str  # the filter the page was asked with, e.g. "product:5"

    def encode(self) -> str:
        return base64.urlsafe_b64encode(self.model_dump_json().encode()).decode()


def decode(value: str, scope: str) -> Cursor:
    try:
        cursor = Cursor.model_validate_json(base64.urlsafe_b64decode(value.encode()))
    except (ValueError, ValidationError):
        raise HTTPException(422, "Invalid cursor")
    if cursor.scope != scope:
        raise HTTPException(422, "This cursor belongs to a different filter")
    return cursor


@router.get("")
def list_movements(
    product_id: int | None = Query(None, ge=1, le=2**31 - 1),
    warehouse_id: int | None = Query(None, ge=1, le=2**31 - 1),
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = Query(None, max_length=300),
    membership: Membership = Depends(current_membership),
    db: Session = Depends(get_db),
):
    """Newest first. Send next_cursor back to get the following page; null means there is none."""
    if (product_id is None) == (warehouse_id is None):
        raise HTTPException(422, "Send exactly one of product_id or warehouse_id")
    org_id = membership.organization_id
    # The company is checked before anything is read: another company's id is "not found", not "empty".
    if product_id is not None:
        found = db.scalar(select(Product.id).where(Product.id == product_id, Product.organization_id == org_id))
        scope, wanted = f"product:{product_id}", Stock.product_id == product_id
    else:
        found = db.scalar(select(Warehouse.id).where(Warehouse.id == warehouse_id, Warehouse.organization_id == org_id))
        scope, wanted = f"warehouse:{warehouse_id}", Stock.warehouse_id == warehouse_id
    if found is None:
        raise HTTPException(404, "Product not found" if product_id is not None else "Warehouse not found")

    query = (
        select(
            StockMovement.id, StockMovement.change, StockMovement.reason, StockMovement.order_id,
            StockMovement.created_at, Stock.product_id, Product.sku.label("product_sku"),
            Product.name.label("product_name"), Stock.warehouse_id, Warehouse.name.label("warehouse_name"),
        )
        # Every join carries the company too: the composite keys make it true, this makes it visible.
        .join(Stock, (Stock.organization_id == StockMovement.organization_id) & (Stock.id == StockMovement.stock_id))
        .join(Product, (Product.organization_id == Stock.organization_id) & (Product.id == Stock.product_id))
        .join(Warehouse, (Warehouse.organization_id == Stock.organization_id) & (Warehouse.id == Stock.warehouse_id))
        .where(StockMovement.organization_id == org_id, wanted)
    )
    if cursor is not None:
        query = query.where(StockMovement.id < decode(cursor, scope).id)
    # Plan this statement for its values, in this transaction only. After 5 runs psycopg prepares a statement and
    # PostgreSQL may keep one generic plan that ignores the values: for a warehouse that made this query 20-30x
    # slower in a measurement (ADR 0017). The other endpoints keep their prepared statements.
    # LOCAL on purpose: it ends with this transaction whatever happens to it. A plain SET is undone today only because
    # this request rolls back; a commit added later (an audit row, say) would leave it on the pooled connection for
    # every request after it. test_the_plan_setting_does_not_outlive_the_request guards that.
    db.execute(text("SET LOCAL plan_cache_mode = force_custom_plan"))
    # One more than asked for: its presence says whether another page exists.
    rows = db.execute(query.order_by(StockMovement.id.desc()).limit(limit + 1)).all()
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = Cursor(id=rows[-1].id, scope=scope).encode()
    return {"items": [dict(row._mapping) for row in rows], "next_cursor": next_cursor}
