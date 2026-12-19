"""The payment worker. Normal processing and recovery are the same code (docs/milestone3-payments.md).

Each job is three steps, and no database transaction is open during the provider call:
  1. claim  (short transaction): lock one due attempt, mark it "sent", take a new claim number
  2. call   the provider
  3. record (short transaction): only if the claim number is still ours
A worker can die between any two steps; the next one finds a "sent" attempt and asks the provider.
"""

import logging
import os
import random
import time
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import engine
from app.inventory import service as inventory
from app.orders.models import Order, OrderItem
from app.payments import provider
from app.payments.models import PaymentAttempt

log = logging.getLogger("stockflow.payments")

FINAL = ("succeeded", "declined", "voided")


def _setting(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def lease_seconds() -> float:
    return _setting("PAYMENT_LEASE_SECONDS", 120)


def max_tries() -> int:
    return int(_setting("PAYMENT_MAX_TRIES", 8))


def deadline() -> timedelta:
    return timedelta(seconds=_setting("PAYMENT_DEADLINE_SECONDS", 1800))


def backoff_seconds(tries: int) -> float:
    """5 s, 10 s, 20 s ... capped at 5 min, then a random 50-100 % of it (jitter), so attempts that
    failed together do not all come back at the same instant."""
    full = min(_setting("PAYMENT_RETRY_BASE_SECONDS", 5) * 2 ** (tries - 1), 300)
    return full * random.uniform(0.5, 1.0)


def _seconds(value: float):
    return func.make_interval(0, 0, 0, 0, 0, 0, value)


class LostClaim(Exception):
    """Another worker claimed the attempt (or it is finished): write nothing."""


@dataclass
class Claim:
    attempt_id: int
    claim_number: int
    reference: str
    amount: Decimal
    token: str
    first: bool  # True: never sent before, so charging is safe


def _out_of_retries(db: Session, attempt: PaymentAttempt) -> bool:
    return attempt.tries >= max_tries() or db.scalar(select(func.now())) - attempt.sent_at > deadline()


def _to_review(db: Session, attempt: PaymentAttempt):
    """We could not find out. Stock stays reserved until a person decides."""
    attempt.status = "needs_review"
    attempt.lease_expires_at = None
    db.get(Order, attempt.order_id, with_for_update=True).status = "payment_review"


def claim_next() -> Claim | None:
    with Session(engine) as db:
        while True:
            attempt = db.scalar(
                select(PaymentAttempt)
                .where(
                    PaymentAttempt.status.in_(("pending", "sent")),
                    PaymentAttempt.next_run_at <= func.now(),
                    or_(PaymentAttempt.lease_expires_at.is_(None), PaymentAttempt.lease_expires_at < func.now()),
                )
                .order_by(PaymentAttempt.next_run_at, PaymentAttempt.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if attempt is None:
                return None
            if attempt.status == "sent" and _out_of_retries(db, attempt):  # e.g. it keeps killing workers
                _to_review(db, attempt)
                db.commit()
                continue
            first = attempt.status == "pending"
            if first:
                attempt.status = "sent"  # committed BEFORE the call: "may have reached the provider"
                attempt.sent_at = attempt.sent_at or func.now()  # first send: the time limit starts here
            attempt.tries += 1
            attempt.claim_number += 1
            attempt.lease_expires_at = func.now() + _seconds(lease_seconds())
            db.flush()
            claim = Claim(
                attempt.id, attempt.claim_number, attempt.reference, attempt.amount, attempt.payment_token, first
            )
            db.commit()
            return claim


def ask_provider(claim: Claim) -> str | None:
    """Returns a final outcome, "unavailable" (charge not executed), or None when we do not know."""
    if claim.first:
        outcome = provider.charge(claim.reference, claim.amount, claim.token)
        if outcome == "unavailable":
            return outcome
    else:  # a retry never charges again
        outcome = provider.status(claim.reference)
        if outcome == "not_found":
            # "Not found" may mean "not yet". Void blocks a late charge; only then is it safe to fail.
            outcome = provider.void(claim.reference)
    return outcome if outcome in FINAL else None


def finish(db: Session, attempt: PaymentAttempt, outcome: str):
    """Apply a final outcome. The caller holds the attempt row lock and commits.
    Stock is released in the same transaction that fails the order, so it happens exactly once."""
    attempt.status = outcome
    attempt.finished_at = func.now()
    attempt.lease_expires_at = None
    order = db.get(Order, attempt.order_id, with_for_update=True)
    if outcome == "succeeded":
        order.status = "paid"
        return
    order.status = "payment_failed"
    items = dict(
        db.execute(select(OrderItem.product_id, OrderItem.quantity).where(OrderItem.order_id == order.id)).all()
    )
    inventory.release(db, order.organization_id, order.warehouse_id, items, order.id)


def record(claim: Claim, outcome: str | None):
    with Session(engine) as db:
        attempt = db.scalar(
            select(PaymentAttempt)
            .where(
                PaymentAttempt.id == claim.attempt_id,
                PaymentAttempt.claim_number == claim.claim_number,
                PaymentAttempt.status == "sent",
            )
            .with_for_update()
        )
        if attempt is None:
            raise LostClaim()
        if outcome in FINAL:
            finish(db, attempt, outcome)
        elif _out_of_retries(db, attempt):
            _to_review(db, attempt)
        else:
            if outcome == "unavailable":
                attempt.status = "pending"  # explicitly not executed: charging again is allowed
            attempt.next_run_at = func.now() + _seconds(backoff_seconds(attempt.tries))
            attempt.lease_expires_at = None
        db.commit()


def process_one(before_call=None, after_call=None) -> bool:
    """Handle one due attempt; False if there was none. The hooks are for tests (simulated crashes)."""
    claim = claim_next()
    if claim is None:
        return False
    if before_call:
        before_call()
    outcome = ask_provider(claim)
    if after_call:
        after_call()
    try:
        record(claim, outcome)
    except LostClaim:
        log.warning("attempt %s: claim lost, result discarded", claim.attempt_id)
    return True


def run_pending() -> int:
    count = 0
    while process_one():
        count += 1
    return count


def run_forever(poll_seconds: float = 1.0):
    log.info("payment worker started")
    while True:
        try:
            if not process_one():
                time.sleep(poll_seconds)
        except Exception:
            log.exception("payment job crashed; it is retried after its lease expires")
            time.sleep(poll_seconds)
