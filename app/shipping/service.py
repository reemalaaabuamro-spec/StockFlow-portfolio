"""The shipping worker (docs/milestone3-shipping.md). Same three steps as payments:
claim (short transaction), call the provider, record (only if the claim is still ours).

Differences from payments: a failure never cancels the order, there is no void, and a reference that the
provider does not know is simply created again.
"""

import logging
import os
import random
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import engine
from app.observe import following
from app.orders.models import Order
from app.payments.circuit import Breaker
from app.payments.models import PaymentConflict
from app.shipping import provider
from app.shipping.models import OutboxMessage, Shipment

log = logging.getLogger("stockflow.shipping")

breaker = Breaker(2, "shipping", Shipment)


def _setting(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def max_tries() -> int:
    return int(_setting("SHIPPING_MAX_TRIES", 8))


def notification_max_tries() -> int:
    """About a day: the wait between tries soon reaches its 5-minute limit (less the jitter)."""
    return int(_setting("NOTIFICATION_MAX_TRIES", 400))


def deadline() -> timedelta:
    return timedelta(seconds=_setting("SHIPPING_DEADLINE_SECONDS", 24 * 3600))


def backoff_seconds(tries: int) -> float:
    full = min(_setting("SHIPPING_RETRY_BASE_SECONDS", 5) * 2 ** min(tries - 1, 30), 300)  # a huge power does not fit a float
    return full * random.uniform(0.5, 1.0)  # jitter


def _seconds(value: float):
    return func.make_interval(0, 0, 0, 0, 0, 0, value)


def queue_shipment(db: Session, order: Order):
    """Called inside the transaction that marks the order paid, so no paid order is forgotten."""
    db.add(Shipment(organization_id=order.organization_id, order_id=order.id, reference=f"ship_{uuid.uuid4().hex}"))


def announce_shipped(db: Session, order: Order):
    """The fact and the notification about it commit together. Safe to repeat: one message per order."""
    db.execute(
        insert(OutboxMessage)
        .values(organization_id=order.organization_id, order_id=order.id, kind="order_shipped")
        .on_conflict_do_nothing(constraint="uq_outbox_order_kind")
    )


def _blocked():
    """SQL condition on a shipment: its order has a payment contradiction nobody has closed."""
    return or_(
        exists().where(PaymentConflict.order_id == Shipment.order_id, PaymentConflict.closed_at.is_(None)),
        exists().where(Order.id == Shipment.order_id, Order.status == "payment_conflict"),
    )


def may_create(shipment_id: int) -> bool:
    with Session(engine) as db:
        return db.scalar(select(Shipment.id).where(Shipment.id == shipment_id, ~_blocked())) is not None


@dataclass
class Claim:
    shipment_id: int
    claim_number: int
    reference: str
    order_id: int
    lookup_first: bool  # True: it may already exist at the provider
    probe: bool
    request_id: str | None  # the request that placed the order


def _set_order(db: Session, order_id: int, status: str):
    """Move the order along the shipping states. Never overwrites a payment conflict."""
    order = db.get(Order, order_id, with_for_update=True)
    if order.status in ("paid", "shipping_pending", "shipping_review"):
        order.status = status
        return order
    return None


def _to_review(db: Session, shipment: Shipment):
    shipment.status = "needs_review"
    shipment.lease_expires_at = None
    _set_order(db, shipment.order_id, "shipping_review")


def _too_old(db: Session, shipment: Shipment) -> bool:
    return db.scalar(select(func.now())) - shipment.queued_at > deadline()


def _request_of(db: Session, order_id: int) -> str | None:
    return db.scalar(select(Order.request_id).where(Order.id == order_id))


def claim_next() -> Claim | None:
    with Session(engine) as db:
        while True:
            allowed, probing = breaker.enter(db)
            if not allowed:
                return None
            conditions = [
                # A blocked order is never created; a "sent" one is still looked up.
                or_(Shipment.status == "sent", and_(Shipment.status == "pending", ~_blocked())),
                or_(Shipment.lease_expires_at.is_(None), Shipment.lease_expires_at < func.now()),
            ]
            if probing is None:
                conditions.append(Shipment.next_run_at <= func.now())
            shipment = db.scalar(
                select(Shipment)
                .where(*conditions)
                .order_by(Shipment.next_run_at, Shipment.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if shipment is None:
                return None
            if _too_old(db, shipment) or (shipment.status == "sent" and shipment.tries >= max_tries()):
                _to_review(db, shipment)
                db.commit()
                continue
            lookup_first = shipment.status == "sent"
            shipment.status = "sent"  # committed BEFORE the call
            shipment.tries += 1
            shipment.claim_number += 1
            shipment.lease_expires_at = func.now() + _seconds(_setting("SHIPPING_LEASE_SECONDS", 120))
            _set_order(db, shipment.order_id, "shipping_pending")
            if probing is not None:
                breaker.reserve_probe(db, probing)
            db.flush()
            claim = Claim(
                shipment.id, shipment.claim_number, shipment.reference, shipment.order_id,
                lookup_first, probing is not None, _request_of(db, shipment.order_id),
            )
            db.commit()
            return claim


def ask_provider(claim: Claim) -> tuple[str | None, str | None]:
    if not claim.lookup_first:
        return provider.create(claim.reference, claim.order_id)
    answer, tracking = provider.lookup(claim.reference)
    if answer == "not_found":
        if not may_create(claim.shipment_id):  # checked before EVERY create
            return "hold", None
        return provider.create(claim.reference, claim.order_id)  # same reference: cannot ship twice
    if answer == "unavailable":
        return "lookup_unavailable", None  # unlike a create, this says nothing about the shipment
    return answer, tracking


def record(claim: Claim, answer: str | None, tracking: str | None):
    with Session(engine) as db:
        shipment = db.scalar(
            select(Shipment)
            .where(
                Shipment.id == claim.shipment_id,
                Shipment.claim_number == claim.claim_number,
                Shipment.status == "sent",
            )
            .with_for_update()
        )
        if shipment is None:
            log.warning("shipment %s: claim lost, result discarded", claim.shipment_id)
            return
        healthy = answer not in (None, "unavailable", "lookup_unavailable")
        if answer == "created":
            shipment.status = "created"
            shipment.tracking_number = tracking
            shipment.finished_at = func.now()
            shipment.lease_expires_at = None
            order = _set_order(db, shipment.order_id, "shipped")
            if order is not None:  # None: held by a payment conflict, announced if an admin continues it
                announce_shipped(db, order)
        else:
            if answer in ("unavailable", "hold"):
                shipment.status = "pending"  # nothing was created
            if shipment.status == "pending" or answer == "lookup_unavailable" or (claim.probe and not healthy):
                shipment.tries -= 1  # an outage or a held order is not a failed try
            if shipment.status == "sent" and shipment.tries >= max_tries():
                _to_review(db, shipment)
            else:
                shipment.next_run_at = func.now() + _seconds(backoff_seconds(max(shipment.tries, 1)))
                shipment.lease_expires_at = None
        breaker.note(db, healthy)
        db.commit()


def process_one(before_call=None, after_call=None) -> bool:
    """Handle one due shipment; False if there was none. The hooks simulate crashes in tests."""
    claim = claim_next()
    if claim is None:
        return False
    with following(claim.request_id):
        if before_call:
            before_call()
        answer, tracking = ask_provider(claim)
        if after_call:
            after_call()
        record(claim, answer, tracking)
        log.info("order %s: shipping answered %s", claim.order_id, answer or "nothing usable")
    return True


def deliver_one() -> bool:
    """Send one due notification. At-least-once: the receiver deduplicates on the row id."""
    with Session(engine) as db:
        message = db.scalar(
            select(OutboxMessage)
            .where(
                OutboxMessage.sent_at.is_(None),
                OutboxMessage.gave_up_at.is_(None),
                OutboxMessage.next_run_at <= func.now(),
            )
            .order_by(OutboxMessage.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if message is None:
            return False
        if message.tries >= notification_max_tries():
            log.error("ALERT notification %s of order %s given up after %s tries", message.kind, message.order_id, message.tries)
            message.gave_up_at = func.now()
            db.commit()
            return True  # there may be others
        message.tries += 1
        message.next_run_at = func.now() + _seconds(max(backoff_seconds(message.tries), 30))  # acts as a lease
        key, order_id, kind, message_id = f"outbox-{message.id}", message.order_id, message.kind, message.id
        origin = _request_of(db, order_id)
        db.commit()
    with following(origin):
        delivered = provider.notify(key, order_id, kind)
        if delivered:
            with Session(engine) as db:
                db.get(OutboxMessage, message_id).sent_at = func.now()
                db.commit()
        log.info("order %s: notification %s %s", order_id, kind, "delivered" if delivered else "not delivered")
    return True


def run_pending() -> int:
    count = 0
    while process_one():
        count += 1
    while deliver_one():
        pass
    return count


def run_forever(poll_seconds: float = 1.0):
    log.info("shipping worker started")
    while True:
        try:
            worked = process_one()
            worked = deliver_one() or worked
            if not worked:
                time.sleep(poll_seconds)
        except Exception:
            log.exception("shipping job crashed; it is retried after its lease expires")
            time.sleep(poll_seconds)
