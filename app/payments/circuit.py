"""Circuit breaker: when a provider is down, stop calling it, and stop blaming the orders.

One instance per provider, each with its own row, so a shipping outage never stops payments.
"""

import logging
import os
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.payments.models import PaymentAttempt, PaymentCircuit

log = logging.getLogger("stockflow.circuit")


class Breaker:
    def __init__(self, row_id: int, name: str, queue_model):
        self.row_id = row_id
        self.name = name  # "payment" or "shipping": used for logs and settings
        self.queue = queue_model  # the rows waiting for this provider

    def _setting(self, suffix: str, default: float) -> float:
        return float(os.environ.get(f"{self.name.upper()}_{suffix}", default))

    def _row(self, db: Session, lock: bool = False) -> PaymentCircuit:
        return db.get(PaymentCircuit, self.row_id, populate_existing=True, with_for_update=lock or None)

    def seconds_left(self, db: Session) -> float:
        """How long calls stay paused; 0 when calls (or a probe) are allowed."""
        left = db.scalar(
            select(func.extract("epoch", PaymentCircuit.open_until - func.now())).where(
                PaymentCircuit.id == self.row_id
            )
        )
        return max(float(left or 0), 0)

    def enter(self, db: Session) -> tuple[bool, PaymentCircuit | None]:
        """Before claiming work. Returns (allowed, circuit-row-if-this-is-the-probe).

        While open, the row is locked so that only one worker can become the probe.
        """
        if self._row(db).opened_at is None:
            return True, None
        row = self._row(db, lock=True)
        if row.opened_at is None:
            return True, None
        if row.open_until > db.scalar(select(func.now())):
            return False, None
        return True, row

    def reserve_probe(self, db: Session, row: PaymentCircuit):
        """Keep other workers out while the probe runs."""
        row.open_until = db.scalar(select(func.now())) + timedelta(seconds=self._setting("CIRCUIT_OPEN_SECONDS", 30))

    def note(self, db: Session, healthy: bool):
        """Record the result of one provider call (inside the caller's transaction)."""
        row = self._row(db)
        if healthy and row.failures == 0 and row.opened_at is None:
            return  # the normal case: no lock, no write
        row = self._row(db, lock=True)
        if healthy:
            if row.opened_at is not None:
                self._resume(db)
            row.failures, row.opened_at, row.open_until = 0, None, None
            return
        row.failures += 1
        if row.opened_at is None and row.failures >= int(self._setting("CIRCUIT_THRESHOLD", 5)):
            log.error("ALERT %s provider unavailable: %s failed calls in a row, pausing", self.name, row.failures)
            row.opened_at = func.now()
        if row.opened_at is not None:
            pause = self._setting("CIRCUIT_OPEN_SECONDS", 30)
            row.open_until = func.now() + func.make_interval(0, 0, 0, 0, 0, 0, pause)

    def _resume(self, db: Session):
        """Spread the backlog over a window instead of sending it all at once."""
        log.warning("%s provider recovered; resuming waiting work gradually", self.name)
        queue = self.queue
        # SKIP LOCKED: a row another worker is writing is left alone. Waiting for it here, while
        # holding the circuit row it may be waiting for, would deadlock.
        waiting = select(queue.id).where(queue.status.in_(("pending", "sent"))).with_for_update(skip_locked=True)
        spread = func.random() * self._setting("RESUME_SPREAD_SECONDS", 60)
        db.execute(
            update(queue)
            .where(queue.id.in_(waiting))
            .values(next_run_at=func.now() + func.make_interval(0, 0, 0, 0, 0, 0, spread))
        )


payments = Breaker(1, "payment", PaymentAttempt)

# The payment code calls the module directly.
seconds_left, enter, reserve_probe, note = payments.seconds_left, payments.enter, payments.reserve_probe, payments.note
