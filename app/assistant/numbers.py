"""Every number the assistant may speak about, calculated here and not by a language model (ADR 0028).

Each function takes the company from its caller, never from the model.
"""

from datetime import date, datetime, time, timedelta
from math import floor

from sqlalchemy import func, or_, select, true
from sqlalchemy.orm import Session

from app.catalog.models import Product
from app.catalog.routes import like_pattern
from app.inventory.models import Stock, StockMovement
from app.orders.models import Order, OrderItem

LOOK_BACK = 28  # days: four whole weeks, so that a quiet weekend weighs the same for every product
AT_LEAST = 7  # a company that started yesterday did not sell for 28 days, but one day says nothing about a week
MOST_ROWS = 50


def _sold(organization_id: int, since):
    """Pieces per product. A failed payment gave its stock back, so it was no sale."""
    return (
        select(OrderItem.product_id, func.sum(OrderItem.quantity).label("sold"))
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.organization_id == organization_id, Order.created_at >= since, Order.status != "payment_failed")
        .group_by(OrderItem.product_id)
        .subquery()
    )


def _on_hand(organization_id: int):
    """In all warehouses together. Pieces reserved by unpaid orders are already taken off."""
    return (
        select(Stock.product_id, func.sum(Stock.quantity).label("on_hand"))
        .where(Stock.organization_id == organization_id)
        .group_by(Stock.product_id)
        .subquery()
    )


def _now(db: Session):
    return db.scalar(select(func.localtimestamp()))  # orders.created_at has no zone; the connection is in UTC


def running_out(db: Session, organization_id: int, within_days: int | None = None) -> list[dict]:
    """How long products last if they go on selling as they did, the most urgent first. With within_days only those
    that are gone by then."""
    now = _now(db)
    first = db.scalar(select(func.min(Order.created_at)).where(
        Order.organization_id == organization_id, Order.created_at >= now - timedelta(days=LOOK_BACK)))
    if first is None:
        return []
    days = min(max((now - first).total_seconds() / 86400, AT_LEAST), LOOK_BACK)
    sold, on_hand = _sold(organization_id, now - timedelta(days=LOOK_BACK)), _on_hand(organization_id)
    left = func.coalesce(on_hand.c.on_hand, 0)
    rows = db.execute(
        select(Product.sku, Product.name, left, sold.c.sold)
        .join(sold, sold.c.product_id == Product.id)
        .outerjoin(on_hand, on_hand.c.product_id == Product.id)
        .where(Product.organization_id == organization_id, Product.deleted_at.is_(None),
               true() if within_days is None else left * days <= within_days * sold.c.sold)
        .order_by(left * 1.0 / sold.c.sold, Product.id)
        .limit(MOST_ROWS)
    )
    today: date = now.date()
    result = []
    for sku, name, quantity, pieces in rows:
        days_left = float(quantity) * days / float(pieces)
        result.append({
            "sku": sku, "name": name, "on_hand": int(quantity), "sold_per_day": round(float(pieces) / days, 2),
            "days_left": floor(days_left * 10) / 10,
            # Further ahead a date would only pretend to know, and at some point there is none.
            "runs_out_on": (today + timedelta(days=floor(days_left))).isoformat() if days_left <= 365 else None,
        })
    return result


def find_stock(db: Session, organization_id: int, search: str) -> list[dict]:
    """How many pieces there are of the products whose name or SKU contains this."""
    on_hand, pattern = _on_hand(organization_id), like_pattern(search.strip())
    rows = db.execute(
        select(Product.sku, Product.name, func.coalesce(on_hand.c.on_hand, 0))
        .outerjoin(on_hand, on_hand.c.product_id == Product.id)
        .where(Product.organization_id == organization_id, Product.deleted_at.is_(None),
               or_(Product.name.ilike(pattern, escape="\\"), Product.sku.ilike(pattern, escape="\\")))
        .order_by(Product.id)
        .limit(MOST_ROWS)
    )
    return [{"sku": sku, "name": name, "on_hand": int(quantity)} for sku, name, quantity in rows]


def best_sellers(db: Session, organization_id: int, days: int = LOOK_BACK) -> list[dict]:
    """The ten products sold most in the last days."""
    sold = _sold(organization_id, _now(db) - timedelta(days=days))
    rows = db.execute(
        select(Product.sku, Product.name, sold.c.sold)
        .join(sold, sold.c.product_id == Product.id)
        .where(Product.organization_id == organization_id)
        .order_by(sold.c.sold.desc(), Product.id)
        .limit(10)
    )
    return [{"sku": sku, "name": name, "sold": int(pieces)} for sku, name, pieces in rows]


def activity(db: Session, organization_id: int) -> list[dict]:
    """Orders, sales and deliveries of whole periods, so that nobody has to add up or compare days by themselves.

    A day begins at midnight UTC."""
    today = _now(db).date()
    since = datetime.combine(today - timedelta(days=LOOK_BACK - 1), time())
    ours = (Order.organization_id == organization_id, Order.created_at >= since, Order.status != "payment_failed")
    day = func.date(Order.created_at)
    orders = {d: (count, amount) for d, count, amount in db.execute(
        select(day, func.count(), func.sum(Order.total_amount)).where(*ours).group_by(day))}
    sold = {d: pieces for d, pieces in db.execute(
        select(day, func.sum(OrderItem.quantity)).join(OrderItem, OrderItem.order_id == Order.id).where(*ours).group_by(day))}
    day = func.date(StockMovement.created_at)
    received = {d: pieces for d, pieces in db.execute(
        select(day, func.sum(StockMovement.change))
        .where(StockMovement.organization_id == organization_id, StockMovement.created_at >= since, StockMovement.reason == "receipt")
        .group_by(day))}
    result = []
    for period, first, last in (("today", 0, 0), ("yesterday", 1, 1), ("last 7 days", 0, 6), ("the 7 days before", 7, 13),
                                (f"last {LOOK_BACK} days", 0, LOOK_BACK - 1)):
        days = [today - timedelta(days=ago) for ago in range(first, last + 1)]
        result.append({
            "period": period, "orders": sum(orders.get(d, (0, 0))[0] for d in days),
            "sales_amount": float(sum(orders.get(d, (0, 0))[1] for d in days)),
            "pieces_sold": int(sum(sold.get(d, 0) for d in days)), "pieces_received": int(sum(received.get(d, 0) for d in days)),
        })
    return result


def latest_orders(db: Session, organization_id: int, count: int = 10) -> list[dict]:
    rows = db.execute(
        select(Order.id, Order.status, Order.total_amount, Order.created_at)
        .where(Order.organization_id == organization_id)
        .order_by(Order.created_at.desc(), Order.id.desc())
        .limit(count)
    )
    return [{"order": number, "status": status, "sales_amount": float(amount), "created_utc": created.strftime("%Y-%m-%d %H:%M")}
            for number, status, amount, created in rows]
