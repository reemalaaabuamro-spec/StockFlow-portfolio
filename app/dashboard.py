"""GET /dashboard: what the home page shows above the list of orders.

Every number is one cheap statement, and says here why it is cheap (ADR 0018): none reads all the orders of a company.
"""

from fastapi import APIRouter, Depends
from sqlalchemy import exists, func, literal, select
from sqlalchemy.orm import Session

from app.auth.models import Invitation, Membership
from app.auth.security import current_membership
from app.catalog.models import Product
from app.db import get_db
from app.inventory.models import Stock, Warehouse
from app.orders.models import Order
from app.payments.models import PaymentConflict

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

# The orders that wait for a person. All three are in the partial index ix_orders_org_status_rare. payment_failed is
# not here: it is final, nobody has to decide anything.
ATTENTION = ("payment_review", "shipping_review", "payment_conflict")
# Fewer pieces than this in one warehouse is "low". The same for every product (a known limit, README).
LOW_STOCK_BELOW = 10


def anything(db: Session, *conditions) -> bool:
    """Is there at least one row? Stops at the first, so it does not matter how many there are.
    No select_from: an outer FROM would make the database visit every row of the table (measured: 190 ms for orders)."""
    return bool(db.scalar(select(exists().where(*conditions))))


@router.get("")
def dashboard(membership: Membership = Depends(current_membership), db: Session = Depends(get_db)):
    organization_id = membership.organization_id
    # Other statuses are not counted: they have no index, so counting them would read every order of the company.
    counts = dict(
        db.execute(
            select(Order.status, func.count())
            .where(
                Order.organization_id == organization_id,
                # Written into the SQL, so the planner can match them to the partial index.
                Order.status.in_([literal(s, literal_execute=True) for s in ATTENTION]),
            )
            .group_by(Order.status)
        ).all()
    )
    open_conflicts = None  # conflicts are for admins, like GET /payment-conflicts
    if membership.role == "admin":
        open_conflicts = db.scalar(
            select(func.count())
            .select_from(PaymentConflict)
            .where(PaymentConflict.organization_id == organization_id, PaymentConflict.closed_at.is_(None))
        )
    low_stock = db.scalar(
        select(func.count())
        .select_from(Stock)
        .join(Product, (Product.organization_id == Stock.organization_id) & (Product.id == Stock.product_id))
        .where(Stock.organization_id == organization_id, Stock.quantity < LOW_STOCK_BELOW, Product.deleted_at.is_(None))
    )
    # The checklist is for the people who set a company up. An employee has nothing to set up.
    get_started = None
    if membership.role in ("admin", "manager"):
        get_started = {
            "warehouse": anything(db, Warehouse.organization_id == organization_id),
            "products": anything(db, Product.organization_id == organization_id, Product.deleted_at.is_(None)),
            "order": anything(db, Order.organization_id == organization_id),
            # Only an admin can invite, so only an admin is asked to. Done = someone else is in, or was invited.
            "team": None if membership.role != "admin" else (
                db.scalar(select(func.count()).select_from(Membership).where(Membership.organization_id == organization_id)) > 1
                or anything(db, Invitation.organization_id == organization_id)
            ),
        }
    return {
        "needs_attention": {**{status: counts.get(status, 0) for status in ATTENTION}, "open_conflicts": open_conflicts},
        "low_stock": {"below": LOW_STOCK_BELOW, "count": low_stock},
        "get_started": get_started,
    }
