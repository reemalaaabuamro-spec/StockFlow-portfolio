"""Circuit breaker: when the provider is down, stop calling it, and stop blaming the orders."""

import logging
import os
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.payments.models import PaymentAttempt, PaymentCircuit

log = logging.getLogger("stockflow.payments")


def _setting(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def threshold() -> int:
    return int(_setting("PAYMENT_CIRCUIT_THRESHOLD", 5))


def open_seconds() -> float:
    return _setting("PAYMENT_CIRCUIT_OPEN_SECONDS", 30)


def resume_spread_seconds() -> float:
    return _setting("PAYMENT_RESUME_SPREAD_SECONDS", 60)


def seconds_left(db: Session) -> float:
    """How long calls stay paused; 0 when calls (or a probe) are allowed."""
    left = db.scalar(
        select(func.extract("epoch", PaymentCircuit.open_until - func.now())).where(PaymentCircuit.id == 1)
    )
    return max(float(left or 0), 0)


def enter(db: Session) -> tuple[bool, PaymentCircuit | None]:
    """Before claiming work. Returns (allowed, circuit-row-if-this-is-the-probe).

    While open, the row is locked so that only one worker can become the probe.
    """
    circuit = db.get(PaymentCircuit, 1, populate_existing=True)
    if circuit.opened_at is None:
        return True, None
    circuit = db.get(PaymentCircuit, 1, populate_existing=True, with_for_update=True)
    if circuit.opened_at is None:
        return True, None
    if circuit.open_until > db.scalar(select(func.now())):
        return False, None
    return True, circuit


def reserve_probe(db: Session, circuit: PaymentCircuit):
    """Keep other workers out while the probe runs."""
    circuit.open_until = db.scalar(select(func.now())) + timedelta(seconds=open_seconds())


def note(db: Session, healthy: bool):
    """Record the result of one provider call (inside the caller's transaction)."""
    circuit = db.get(PaymentCircuit, 1, populate_existing=True)
    if healthy and circuit.failures == 0 and circuit.opened_at is None:
        return  # the normal case: no lock, no write
    circuit = db.get(PaymentCircuit, 1, populate_existing=True, with_for_update=True)
    if healthy:
        if circuit.opened_at is not None:
            log.warning("payment provider recovered; resuming waiting payments gradually")
            # Spread the backlog over a window instead of sending it all at once.
            # SKIP LOCKED: a row another worker is writing is left alone. Waiting for it here, while
            # holding the circuit row it may be waiting for, would deadlock.
            waiting = (
                select(PaymentAttempt.id)
                .where(PaymentAttempt.status.in_(("pending", "sent")))
                .with_for_update(skip_locked=True)
            )
            db.execute(
                update(PaymentAttempt)
                .where(PaymentAttempt.id.in_(waiting))
                .values(
                    next_run_at=func.now()
                    + func.make_interval(0, 0, 0, 0, 0, 0, func.random() * resume_spread_seconds())
                )
            )
        circuit.failures, circuit.opened_at, circuit.open_until = 0, None, None
        return
    circuit.failures += 1
    if circuit.opened_at is None and circuit.failures >= threshold():
        log.error("ALERT payment provider unavailable: %s failed calls in a row, pausing", circuit.failures)
        circuit.opened_at = func.now()
    if circuit.opened_at is not None:
        circuit.open_until = func.now() + func.make_interval(0, 0, 0, 0, 0, 0, open_seconds())
